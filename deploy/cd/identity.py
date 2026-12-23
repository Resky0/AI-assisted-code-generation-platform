"""Host-side OIDC verification and separated read-only evidence identities (T029).

The host never trusts approval conclusions reported by the caller. It verifies the
short-lived GitHub OIDC token, independently re-parses the archived request, re-reads
bindings, policy, revocations, approvals and release metadata using separated read-only
identities, and refuses any expired/non-renewable token without falling back to cache.
"""
from . import request as rq
from . import review as rv
from .records import require

GITHUB_ISSUER = "https://token.actions.githubusercontent.com"
MAX_TOKEN_LIFETIME = 600
READ_SCOPES = ("repo_audit", "revocation", "ghcr")


def expected_audience(host_alias, digest):
    rq._match(rq._ALIAS, host_alias, "host alias")
    rq._match(rq._HEX, digest, "digest")
    return f"cd-host:{host_alias}:{digest}"


def decode_oidc_jwt(token, *, jwks_client, audience):
    """Production OIDC verifier using pinned PyJWT + cryptography (deploy/cd/requirements.txt)."""
    import jwt
    signing_key = jwks_client.get_signing_key_from_jwt(token)
    return jwt.decode(
        token,
        signing_key.key,
        algorithms=["RS256"],
        audience=audience,
        issuer=GITHUB_ISSUER,
        options={"require": ["iss", "aud", "exp", "nbf", "iat", "sub"]},
    )


def validate_claims(claims, *, repo_id, repo, workflow, sha, environment, run_id, host_alias,
                    digest, now_epoch):
    """Validate every OIDC claim. Audience only binds identity; it never replaces approval."""
    require(type(claims) is dict, "oidc claims")
    require(claims.get("iss") == GITHUB_ISSUER, "oidc issuer")
    require(claims.get("aud") == expected_audience(host_alias, digest), "oidc audience")
    for field in ("exp", "nbf", "iat"):
        require(type(claims.get(field)) is int, "oidc timestamp")
    exp, nbf, iat = claims["exp"], claims["nbf"], claims["iat"]
    require(iat <= now_epoch and nbf <= now_epoch < exp, "oidc expired or not yet valid")
    require(0 < exp - iat <= MAX_TOKEN_LIFETIME, "oidc lifetime too long")
    require(str(claims.get("repository_id")) == repo_id, "oidc repository id")
    require(claims.get("repository") == repo, "oidc repository")
    require(claims.get("ref") == "refs/heads/main" and claims.get("ref_type") == "branch", "oidc branch")
    require(claims.get("job_workflow_ref") == f"{repo}/{workflow}@refs/heads/main", "oidc workflow")
    require(claims.get("sha") == sha, "oidc sha")
    require(claims.get("environment") == environment, "oidc environment")
    require(str(claims.get("run_id")) == run_id, "oidc run id")
    require(str(claims.get("run_attempt")) == "1", "oidc rerun refused")
    return claims


class ReadIdentity:
    """Separated short-lived read-only identity. Expired without renewal stops immediately."""
    def __init__(self, scope, *, expires_at, now_fn, renew_fn=None):
        require(scope in READ_SCOPES, "unknown read scope")
        self.scope = scope
        self.expires_at = expires_at
        self._now = now_fn
        self._renew = renew_fn
        self.reads = 0

    def ensure_valid(self):
        if self._now() >= self.expires_at:
            require(self._renew is not None, f"{self.scope} identity expired")
            new_expiry = self._renew(self.scope)
            require(type(new_expiry) is int and new_expiry > self._now(), f"{self.scope} renewal failed")
            self.expires_at = new_expiry

    def read(self, required_scope, fn):
        require(self.scope == required_scope, f"wrong identity scope: need {required_scope}")
        self.ensure_valid()
        self.reads += 1
        return fn()

    def write(self, *_args, **_kwargs):
        raise PermissionError(f"{self.scope} identity is strictly read-only")


def verify_submission(*, token, verifier, raw_archive, archive_id, repo_id, repo, environment_name,
                      host_alias, repo_identity, audit_identity, ghcr_identity, repo_source,
                      audit_source, ghcr_source, now_iso, now_epoch, waiver_whitelist=None):
    """Host-side independent verification of OIDC, binding, release, waivers and approval."""
    # Separated identities must be distinct objects with distinct scopes.
    require(repo_identity is not audit_identity and audit_identity is not ghcr_identity
            and repo_identity is not ghcr_identity, "read identities must be separated")
    # 1. Independently parse archive and recompute digest.
    req = rq.parse(raw_archive)
    require(req["source"]["repositoryId"] == repo_id, "request repository mismatch")
    require(req["environment"]["name"] == environment_name, "request environment mismatch")
    require(req["environment"]["hostAlias"] == host_alias, "request host alias mismatch")

    # 2. Verify OIDC token bound to host alias and recomputed digest.
    aud = expected_audience(host_alias, req["digest"])
    claims = verifier(token, aud)
    validate_claims(
        claims,
        repo_id=repo_id,
        repo=repo,
        workflow=req["source"]["workflow"],
        sha=req["source"]["sha"],
        environment=environment_name,
        run_id=req["source"]["runId"],
        host_alias=host_alias,
        digest=req["digest"],
        now_epoch=now_epoch,
    )

    # 3. Independently verify archive binding and policy/revocations via audit_identity.
    bound = audit_identity.read("revocation", lambda: audit_source.read_binding(req["requestId"]))
    require(bound is not None, "binding missing")
    req = rq.verify_binding(raw_archive, bound, archive_id)
    policy = audit_identity.read("revocation", lambda: audit_source.read_policy(req["environment"]["id"]))
    log = audit_identity.read("revocation", lambda: audit_source.read_revocations(now_iso))

    # 4. Independently verify run, approvals and release manifest via repo_identity.
    run_info = repo_identity.read("repo_audit", lambda: repo_source.read_run(req["source"]["runId"]))
    approvals = repo_identity.read("repo_audit", lambda: repo_source.read_approvals(req["source"]["runId"]))
    release_doc = repo_identity.read("repo_audit", lambda: repo_source.read_release(req["target"]["releaseId"]))
    require(type(release_doc) is dict and release_doc.get("status") == "VERIFIED", "release not verified")
    require(release_doc.get("manifestDigest") == req["target"]["manifestDigest"], "release manifest mismatch")

    # 5. Independently verify both image digests exist in GHCR via ghcr_identity.
    for service in ("backend", "frontend"):
        digest = req["target"][service]
        remote = ghcr_identity.read("ghcr", lambda s=service, d=digest: ghcr_source.read_digest(s, d))
        require(remote == digest, f"ghcr {service} digest mismatch")

    # 6. Verify recover incident & waiver whitelist on host (never trusting executor's conclusion).
    if req["action"] == "recover":
        incident = audit_identity.read("revocation", lambda: audit_source.read_incident(req["incidentRef"]["id"]))
        require(type(incident) is dict and incident.get("digest") == req["incidentRef"]["digest"],
                "incident evidence mismatch")
        if waiver_whitelist is not None:
            for item in req["waivedChecks"]:
                require((item["probe"], item["failure"]) in waiver_whitelist, "waiver outside host whitelist")

    # 7. Audience claim never substitutes for environment approval + fresh revocation check.
    review = rv.decide(req, bound, run_info, approvals, policy, log, now_iso)
    require(rv.allowed(req, review, "admit", now_iso), "approval or revocation denied admission")
    return req, bound, review, claims

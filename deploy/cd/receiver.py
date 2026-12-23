"""Restricted local receiver for the host deployment service (T031).

Accepts only bounded UTF-8 JSON for 'submit' and 'status'. Unknown fields, extra commands,
cross-request status queries and expired OIDC tokens are rejected. An accepted submission
returns an acknowledgement (ACCEPTED / ALREADY_ACCEPTED) that never claims deployment
success; the host service retains the environment lock even if the SSH session drops.
"""
from . import baseline as bl
from . import identity as idn
from . import jcs
from . import request as rq
from .records import require

MAX_BYTES = 65536
COMMANDS = ("submit", "status")


class Receiver:
    def __init__(self, *, store, get_host_baseline, repo_id, repo, environment_name, host_alias,
                 verifier, repo_identity, audit_identity, ghcr_identity, repo_source, audit_source,
                 ghcr_source, now_iso_fn, now_epoch_fn, default_owner="oncall-release",
                 waiver_whitelist=None, on_admitted=None):
        self.store = store
        self.get_host_baseline = get_host_baseline
        self.repo_id = repo_id
        self.repo = repo
        self.environment_name = environment_name
        self.host_alias = host_alias
        self.verifier = verifier
        self.repo_identity = repo_identity
        self.audit_identity = audit_identity
        self.ghcr_identity = ghcr_identity
        self.repo_source = repo_source
        self.audit_source = audit_source
        self.ghcr_source = ghcr_source
        self.now_iso = now_iso_fn
        self.now_epoch = now_epoch_fn
        self.default_owner = default_owner
        self.waiver_whitelist = waiver_whitelist
        self.on_admitted = on_admitted
        self._consumed_meta = {}

    def handle_bytes(self, raw_bytes):
        require(type(raw_bytes) is bytes and 0 < len(raw_bytes) <= MAX_BYTES, "message size invalid")
        msg = jcs.loads(raw_bytes)
        require(type(msg) is dict and set(msg) == {"command", "payload"}, "unknown top-level fields")
        command = msg["command"]
        require(command in COMMANDS, "command refused")
        payload = msg["payload"]
        require(type(payload) is dict, "payload must be object")
        if command == "submit":
            result = self._submit(payload)
        else:
            result = self._status(payload)
        return jcs.canonical(result)

    def _submit(self, payload):
        require(set(payload) == {"archive", "archiveId", "oidcToken"}, "unknown submit fields")
        archive_text = payload["archive"]
        archive_id = payload["archiveId"]
        token = payload["oidcToken"]
        require(type(archive_text) is str and type(archive_id) is str and type(token) is str,
                "invalid submit types")
        raw_archive = archive_text.encode("utf-8")
        req, bound, _review, claims = idn.verify_submission(
            token=token,
            verifier=self.verifier,
            raw_archive=raw_archive,
            archive_id=archive_id,
            repo_id=self.repo_id,
            repo=self.repo,
            environment_name=self.environment_name,
            host_alias=self.host_alias,
            repo_identity=self.repo_identity,
            audit_identity=self.audit_identity,
            ghcr_identity=self.ghcr_identity,
            repo_source=self.repo_source,
            audit_source=self.audit_source,
            ghcr_source=self.ghcr_source,
            now_iso=self.now_iso(),
            now_epoch=self.now_epoch(),
            waiver_whitelist=self.waiver_whitelist,
        )
        # Re-check host baseline only for a brand-new operation; replays return existing record.
        op_id = req["requestId"]
        consumed = self.store._consumed()
        if op_id not in consumed:
            bl.check_request(req, bl.export(self.get_host_baseline()))
        outcome, entry = self.store.admit(
            req,
            started_at=self.now_iso(),
            deadline_at=req["expiresAt"],
            next_owner=self.default_owner,
        )
        self._consumed_meta[op_id] = dict(
            digest=req["digest"],
            sha=req["source"]["sha"],
            runId=req["source"]["runId"],
            workflow=req["source"]["workflow"],
        )
        if outcome == "ACCEPTED" and self.on_admitted is not None:
            # Decoupled execution: runs independently of the SSH transport lifecycle.
            self.on_admitted(req, entry)
        return dict(
            operationId=entry["operationId"],
            sequence=entry["sequence"],
            phase=entry["phase"],
            observedVersion=entry["observedVersion"],
            status=outcome,
            terminal=entry["terminal"],
            attribution=entry["attribution"],
            evidenceRef=f"op:{entry['operationId']}:seq:{entry['sequence']}",
        )

    def _status(self, payload):
        require(set(payload) == {"operationId", "oidcToken"}, "unknown status fields")
        op_id = payload["operationId"]
        token = payload["oidcToken"]
        require(type(op_id) is str and type(token) is str, "invalid status types")
        meta = self._consumed_meta.get(op_id)
        if meta is None:
            rows = self.store.history(op_id)
            require(rows, "operation not found")
            # Cross-request query cannot succeed when run metadata is unknown; refuse closed.
            raise ValueError("status requires active originating run context")
        aud = idn.expected_audience(self.host_alias, meta["digest"])
        claims = self.verifier(token, aud)
        # Strict check: non-expired originating run identity only; cross-request queries fail.
        idn.validate_claims(
            claims,
            repo_id=self.repo_id,
            repo=self.repo,
            workflow=meta["workflow"],
            sha=meta["sha"],
            environment=self.environment_name,
            run_id=meta["runId"],
            host_alias=self.host_alias,
            digest=meta["digest"],
            now_epoch=self.now_epoch(),
        )
        return self.store.status(op_id)

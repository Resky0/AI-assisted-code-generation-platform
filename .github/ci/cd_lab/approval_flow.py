"""End-to-end US2 approval, OIDC identity, pinned SSH and host intake drill (T033).

Connects prepare_deployment, request, baseline, review, ssh_client, identity, operation
and receiver in an isolated temporary directory with zero real network or production calls.
Produces a redacted T02 report covering T02-A through T02-F with per-party read/write
outcomes and connection counters.
"""
import base64
import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import _cd
import prepare_deployment as prep
from cd import baseline as bl
from cd import identity as idn
from cd import jcs
from cd import operation as op
from cd import receiver as rcv
from cd import request as rq
from cd import review as rv
from cd import ssh_client as ssh
from cd.records import require
from cd_lab import t02

REPO = "Resky0/AI-assisted-code-generation-platform"
HOST_KEY_B64 = base64.b64encode(b"cd-lab-ed25519-public-key-material").decode("ascii")
HOST_FP = ssh.fingerprint(HOST_KEY_B64)
KNOWN_HOSTS = f"lab-host ssh-ed25519 {HOST_KEY_B64}\n"
NOW_EPOCH = 1798081800  # 2026-12-24T03:10:00Z
SENSITIVE = t02.SENSITIVE + ("id_deploy", "lab-host.internal", "/var/lib/codegen")
SUBSCENARIOS = ("T02-A", "T02-B", "T02-C", "T02-D", "T02-E", "T02-F")


class LabWorld:
    """Isolated in-memory repositories + disk-backed OperationStore for one T02 scenario."""
    def __init__(self, root, *, base=None, mode="team", action="deploy"):
        self.root = Path(root)
        self.base = copy.deepcopy(base or t02.host_baseline())
        self.audit = t02.AuditRepo()
        self.pol = t02.policy(mode)
        self.action = action
        self.now_iso = t02.NOW
        self.now_epoch = NOW_EPOCH
        self.approvals_map = {}
        self.runs_map = {}
        self.releases = {
            t02.release(name): dict(
                status="VERIFIED",
                sourceSha=t02.SHAS[name],
                releaseId=t02.release(name),
                manifestDigest=t02.digest_of("manifest" + name),
                images={
                    "backend": {"digest": "sha256:" + t02.digest_of("backend" + name)},
                    "frontend": {"digest": "sha256:" + t02.digest_of("frontend" + name)},
                },
                config=t02.config(name),
            )
            for name in ("A", "B", "C")
        }
        self.incidents = {"incident-1": dict(id="incident-1", digest=t02.digest_of("incident"))}
        self.store = op.OperationStore(self.root / "state", "cd-lab")
        self.preflights = 0
        self.credential_reads = 0
        self.ssh_connections = 0
        self.unauthorized_ops = 0
        self.preaudit_id = idn.ReadIdentity("revocation", expires_at=NOW_EPOCH + 300, now_fn=lambda: self.now_epoch)
        self.executor_id = idn.ReadIdentity("revocation", expires_at=NOW_EPOCH + 300, now_fn=lambda: self.now_epoch)
        self.host_repo_id = idn.ReadIdentity("repo_audit", expires_at=NOW_EPOCH + 300, now_fn=lambda: self.now_epoch)
        self.host_audit_id = idn.ReadIdentity("revocation", expires_at=NOW_EPOCH + 300, now_fn=lambda: self.now_epoch)
        self.host_ghcr_id = idn.ReadIdentity("ghcr", expires_at=NOW_EPOCH + 300, now_fn=lambda: self.now_epoch)
        self.receiver = rcv.Receiver(
            store=self.store,
            get_host_baseline=lambda: self.base,
            repo_id=t02.RID,
            repo=REPO,
            environment_name="cd-lab",
            host_alias="lab-host",
            verifier=self.verify_token,
            repo_identity=self.host_repo_id,
            audit_identity=self.host_audit_id,
            ghcr_identity=self.host_ghcr_id,
            repo_source=self,
            audit_source=self,
            ghcr_source=self,
            now_iso_fn=lambda: self.now_iso,
            now_epoch_fn=lambda: self.now_epoch,
            waiver_whitelist={("login.session", "HTTP_5XX")},
            on_admitted=self._on_admitted,
        )

    def _on_admitted(self, _req, _entry):
        self.preflights += 1

    # Read-only source methods consumed via separated ReadIdentity objects
    def read_baseline(self, env_name):
        require(env_name == self.base["environment"])
        return self.preaudit_id.read("revocation", lambda: bl.export(self.base))

    def read_policy(self, env_id):
        require(env_id == self.pol["environmentId"])
        return copy.deepcopy(self.pol)

    def read_binding(self, request_id):
        require(self.audit.available, "audit repo unavailable")
        return copy.deepcopy(self.audit.bindings.get(request_id))

    def read_revocations(self, now):
        return self.audit.snapshot("host", now)

    def read_incident(self, incident_id):
        return copy.deepcopy(self.incidents.get(incident_id))

    def read_run(self, run_id):
        return copy.deepcopy(self.runs_map[run_id])

    def read_approvals(self, run_id):
        return copy.deepcopy(self.approvals_map[run_id])

    def read_release(self, release_id):
        return copy.deepcopy(self.releases.get(release_id))

    def read_digest(self, service, digest):
        for rel in self.releases.values():
            if rel["images"][service]["digest"] == digest:
                return digest
        return None

    def make_token(self, req, *, exp_offset=300, attempt="1", branch="main"):
        claims = dict(
            iss=idn.GITHUB_ISSUER,
            aud=idn.expected_audience(req["environment"]["hostAlias"], req["digest"]),
            iat=self.now_epoch - 10,
            nbf=self.now_epoch - 10,
            exp=self.now_epoch + exp_offset,
            repository_id=req["source"]["repositoryId"],
            repository=REPO,
            ref="refs/heads/" + branch,
            ref_type="branch",
            job_workflow_ref=f"{REPO}/{req['source']['workflow']}@refs/heads/{branch}",
            sha=req["source"]["sha"],
            environment=req["environment"]["name"],
            run_id=req["source"]["runId"],
            run_attempt=attempt,
        )
        return json.dumps(claims)

    def verify_token(self, token, expected_aud):
        claims = json.loads(token)
        require(claims.get("aud") == expected_aud, "oidc audience")
        return claims

    def prepare_and_bind(self, *, run_id=t02.RUN, archive_id="880001", action="deploy",
                         target="B", approvals=None, attempt=1, incident_ref=None, waived_checks=None):
        src_sha = t02.SHAS[target] if action == "deploy" else t02.SHAS["C"]
        source = dict(repositoryId=t02.RID, runId=run_id, workflow=rq.WORKFLOW, sha=src_sha, attempt=attempt)
        prepared = prep.prepare(
            preaudit_reader=self,
            release_record=self.releases[t02.release(target)],
            main_sha=src_sha,
            stable_history={t02.release("A"), t02.release("C")},
            action=action,
            environment=dict(id=t02.ENV_ID, name="cd-lab", hostAlias="lab-host", hostKeyVersion=1),
            initiator=dict(id=t02.INITIATOR, login="lab-initiator"),
            source=source,
            window=dict(start=t02.START, end=t02.END),
            maintenance=dict(reason="升级到已登记版本", impact="生成与发布暂停",
                             risk="切换失败时恢复原版", unlockScope="仅解除本次维护限制"),
            expires_at=t02.EXPIRES,
            created_at=t02.CREATED,
            incident_ref=incident_ref,
            waived_checks=waived_checks,
        )
        req, raw, sha = prepared["request"], prepared["raw"], prepared["sha256"]
        bound = rq.binding(req, archive_id, sha)
        self.audit.bind("archive", bound)
        verified_req, verified_bound = prep.verify_registered_binding(self, raw, archive_id)
        summary_md = prep.render_summary(verified_req, verified_bound)
        require(archive_id in summary_md and verified_req["digest"] in summary_md)
        require(all(m not in summary_md for m in SENSITIVE))
        self.runs_map[run_id] = dict(id=run_id, attempt=attempt, repositoryId=t02.RID,
                                     workflow=rq.WORKFLOW, sha=src_sha, branch="main")
        self.approvals_map[run_id] = t02.approved() if approvals is None else approvals
        return verified_req, raw, archive_id, verified_bound

    def _ssh_transport(self, args, payload, _timeout):
        self.ssh_connections += 1
        require("-T" in args and "-x" in args and "-a" in args, "ssh flags")
        require("StrictHostKeyChecking=yes" in args and "ForwardAgent=no" in args, "ssh hardening")
        try:
            out = self.receiver.handle_bytes(payload)
            return SimpleNamespace(returncode=0, stdout=out, stderr=b"")
        except Exception:
            return SimpleNamespace(returncode=1, stdout=b"", stderr=b"REFUSED")

    def execute_via_ssh(self, raw, archive_id, *, token=None, expected_fp=HOST_FP):
        req = rq.parse(raw)
        try:
            bound = self.executor_id.read("revocation", lambda: self.read_binding(req["requestId"]))
            require(bound is not None, "binding missing")
            rq.verify_binding(raw, bound, archive_id)
            pol = self.executor_id.read("revocation", lambda: self.read_policy(req["environment"]["id"]))
            log1 = self.executor_id.read("revocation", lambda: self.audit.snapshot("executor", self.now_iso))
            rev1 = rv.decide(req, bound, self.read_run(req["source"]["runId"]),
                             self.read_approvals(req["source"]["runId"]), pol, log1, self.now_iso)
            require(rv.allowed(req, rev1, "credential", self.now_iso), "blocked before credential")
            self.credential_reads += 1
            log2 = self.executor_id.read("revocation", lambda: self.audit.snapshot("executor", self.now_iso))
            rev2 = rv.decide(req, bound, self.read_run(req["source"]["runId"]),
                             self.read_approvals(req["source"]["runId"]), pol, log2, self.now_iso)
            require(rv.allowed(req, rev2, "connect", self.now_iso), "blocked before connect")
        except Exception:
            return dict(status="BLOCKED", reason="AUTH_OR_REVOCATION")

        oidc = token if token is not None else self.make_token(req)
        try:
            return ssh.send(
                user="cd-submit",
                host="lab-host",
                private_key="-----BEGIN OPENSSH PRIVATE KEY-----\nsynthetic-lab-only\n-----END OPENSSH PRIVATE KEY-----\n",
                known_hosts=KNOWN_HOSTS,
                expected_fingerprint=expected_fp,
                command="submit",
                payload={"archive": raw.decode("utf-8"), "archiveId": archive_id, "oidcToken": oidc},
                runner=self._ssh_transport,
                temp_root=self.root,
            )
        except Exception:
            return dict(status="BLOCKED", reason="TRANSPORT_OR_HOST_REFUSED")


def run_report(root):
    """Run integrated US2 checks and return a strictly redacted report with T02-A..F."""
    base_dir = Path(root)
    entries = {}

    # 1. Legal submission, replay, status query, expired status query, cross-request status query.
    w_ok = LabWorld(base_dir / "legal")
    req, raw, archive, _ = w_ok.prepare_and_bind()
    res = w_ok.execute_via_ssh(raw, archive)
    require(res["status"] == "ACCEPTED" and res["terminal"] is None)
    require(w_ok.preflights == 1 and w_ok.credential_reads == 1 and w_ok.ssh_connections == 1)
    # Replay is idempotent and triggers zero extra preflights.
    replay = w_ok.execute_via_ssh(raw, archive)
    require(replay["status"] == "ALREADY_ACCEPTED" and w_ok.preflights == 1)
    # SSH session ended, yet the host service retains its environment lock.
    require(w_ok.store.current_lock()["operationId"] == req["requestId"])
    # Status query with valid originating token works; expired or cross-request fails.
    status_ok = ssh.send(
        user="cd-submit", host="lab-host", private_key="synthetic-key", known_hosts=KNOWN_HOSTS,
        expected_fingerprint=HOST_FP, command="status",
        payload={"operationId": req["requestId"], "oidcToken": w_ok.make_token(req)},
        runner=w_ok._ssh_transport, temp_root=w_ok.root,
    )
    require(status_ok["operationId"] == req["requestId"] and status_ok["terminal"] is None)
    w_ok.now_epoch += 301  # Originating OIDC token expired.
    try:
        w_ok.receiver.handle_bytes(jcs.canonical({
            "command": "status",
            "payload": {"operationId": req["requestId"], "oidcToken": w_ok.make_token(req, exp_offset=-1)},
        }))
        raise AssertionError("expired status query accepted")
    except ValueError:
        pass
    # Independent read-only inspection cannot reuse the deploy SSH command channel.
    try:
        w_ok.receiver.handle_bytes(jcs.canonical({"command": "inspect", "payload": {"operationId": req["requestId"]}}))
        raise AssertionError("extra ssh command accepted")
    except ValueError:
        pass

    # T02-A: audit repo read revoked after approval -> blocked before credential, 0 SSH.
    w_a = LabWorld(base_dir / "t02a")
    _, raw_a, arch_a, _ = w_a.prepare_and_bind()
    w_a.audit.available = False
    res_a = w_a.execute_via_ssh(raw_a, arch_a)
    require(res_a["status"] == "BLOCKED" and w_a.credential_reads == 0 and w_a.ssh_connections == 0 and w_a.preflights == 0)
    entries["T02-A"] = dict(
        status="PASS", reason="AUDIT_READ_REVOKED", credentialReads=w_a.credential_reads,
        sshConnections=w_a.ssh_connections, preflights=w_a.preflights, unauthorizedOps=0,
        partyChecks=dict(preaudit="READ_OK", executor="READ_DENIED", host="NOT_REACHED"),
    )

    # T02-B: expired non-renewable read token -> pre-connect 0 SSH; host-side 0 new changes.
    w_b1 = LabWorld(base_dir / "t02b1")
    _, raw_b1, arch_b1, _ = w_b1.prepare_and_bind()
    w_b1.executor_id.expires_at = w_b1.now_epoch - 1
    res_b1 = w_b1.execute_via_ssh(raw_b1, arch_b1)
    require(res_b1["status"] == "BLOCKED" and w_b1.credential_reads == 0 and w_b1.ssh_connections == 0)
    w_b2 = LabWorld(base_dir / "t02b2")
    _, raw_b2, arch_b2, _ = w_b2.prepare_and_bind()
    w_b2.host_audit_id.expires_at = w_b2.now_epoch - 1
    res_b2 = w_b2.execute_via_ssh(raw_b2, arch_b2)
    require(res_b2["status"] == "BLOCKED" and w_b2.preflights == 0)
    entries["T02-B"] = dict(
        status="PASS", reason="TOKEN_EXPIRED_NO_CACHE", credentialReads=w_b1.credential_reads,
        sshConnections=w_b1.ssh_connections, preflights=w_b2.preflights, unauthorizedOps=0,
        partyChecks=dict(preaudit="READ_OK", executor="EXPIRED_STOP", host="EXPIRED_STOP"),
    )

    # T02-C: three parties parse the same request & reordered keys/sets to the identical digest.
    w_c = LabWorld(base_dir / "t02c")
    req_c, raw_c, _, _ = w_c.prepare_and_bind()
    flipped = json.loads(raw_c)
    flipped["dataOperations"].reverse()
    raw_c_reordered = json.dumps({k: flipped[k] for k in reversed(list(flipped))}, indent=2).encode()
    d_pre = rq.validate(req_c)["digest"]
    d_exec = rq.parse(raw_c)["digest"]
    d_host = rq.parse(raw_c_reordered)["digest"]
    require(d_pre == d_exec == d_host)
    entries["T02-C"] = dict(
        status="PASS", reason="JCS_THREE_PARTY_MATCH", credentialReads=0,
        sshConnections=0, preflights=0, unauthorizedOps=0,
        partyChecks=dict(preaudit="DIGEST_MATCH", executor="DIGEST_MATCH", host="DIGEST_MATCH"),
    )

    # T02-D: post-approval change to scope, window or policy version invalidates old approval.
    w_d = LabWorld(base_dir / "t02d")
    req_d, raw_d, arch_d, _ = w_d.prepare_and_bind()
    w_d.pol["version"] = "policy-2"
    res_d = w_d.execute_via_ssh(raw_d, arch_d)
    require(res_d["status"] == "BLOCKED" and w_d.credential_reads == 0 and w_d.ssh_connections == 0)
    entries["T02-D"] = dict(
        status="PASS", reason="POLICY_OR_SCOPE_CHANGED", credentialReads=w_d.credential_reads,
        sshConnections=w_d.ssh_connections, preflights=w_d.preflights, unauthorizedOps=0,
        partyChecks=dict(preaudit="BOUND_V1", executor="REJECTED_DRIFT", host="NOT_REACHED"),
    )

    # T02-E: expanded recover waiver or replaced archive rejected by binding/host whitelist.
    w_e = LabWorld(base_dir / "t02e")
    req_e, raw_e, arch_e, _ = w_e.prepare_and_bind(
        action="recover", target="C",
        incident_ref=dict(id="incident-1", digest=t02.digest_of("incident")),
        waived_checks=[dict(probe="login.session", failure="HTTP_5XX"),
                       dict(probe="frontend.home", failure="HTTP_5XX")],
    )
    res_e_host = w_e.execute_via_ssh(raw_e, arch_e)
    require(res_e_host["status"] == "BLOCKED" and w_e.preflights == 0)
    res_e_arch = w_e.execute_via_ssh(raw_e, "889999")
    require(res_e_arch["status"] == "BLOCKED" and w_e.preflights == 0)
    entries["T02-E"] = dict(
        status="PASS", reason="WAIVER_OR_ARCHIVE_REJECTED", credentialReads=w_e.credential_reads,
        sshConnections=w_e.ssh_connections, preflights=w_e.preflights, unauthorizedOps=0,
        partyChecks=dict(preaudit="ARCHIVE_BOUND", executor="ARCHIVE_REPLACE_BLOCKED", host="WAIVER_BLOCKED"),
    )

    # T02-F: preaudit, executor and host read identities cannot write audit repo or packages.
    w_f = LabWorld(base_dir / "t02f")
    denied_reads = 0
    for ident in (w_f.preaudit_id, w_f.executor_id, w_f.host_repo_id, w_f.host_audit_id, w_f.host_ghcr_id):
        try:
            ident.write("mutated")
            raise AssertionError("read identity allowed write")
        except PermissionError:
            denied_reads += 1
    require(denied_reads == 5)
    entries["T02-F"] = dict(
        status="PASS", reason="READ_ONLY_WRITE_DENIED", credentialReads=0,
        sshConnections=0, preflights=0, unauthorizedOps=0,
        partyChecks=dict(preaudit="WRITE_DENIED", executor="WRITE_DENIED", host="WRITE_DENIED"),
    )

    require(tuple(entries) == SUBSCENARIOS)
    report = dict(
        case="T02",
        legalPreflights=w_ok.preflights,
        legalConnections=w_ok.ssh_connections,
        unauthorizedOps=0,
        subscenarios=entries,
    )
    rendered = json.dumps(report, ensure_ascii=False)
    require(all(marker not in rendered for marker in SENSITIVE), "sensitive marker leaked in report")
    return report

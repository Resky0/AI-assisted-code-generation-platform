"""T02 approval and host intake drill. Synthetic versions, memory-only audit repo and host.

Nothing here opens a socket. Counters record every credential read, connection and change
so the drill can prove they stay at zero whenever authority is missing or unknown.
"""
import copy
import hashlib
import json

from cd import baseline as bl
from cd import request as rq
from cd import review as rv
from cd.records import require

RID, RUN, ENV_ID = "900001", "4242", "77"
INITIATOR, REVIEWER, SECOND = "501", "502", "503"
SHAS = {name: c * 40 for name, c in zip("ABC", "abc")}
CREATED, START, END, EXPIRES = ("2026-12-24T02:00:00Z", "2026-12-24T03:00:00Z",
                                "2026-12-24T04:00:00Z", "2026-12-24T05:00:00Z")
NOW = "2026-12-24T03:10:00Z"
KEYS = {"lab-host": "SHA256:" + "k" * 43}
SENSITIVE = ("PRIVATE KEY", "ghs_", "ghp_", "password", "BEGIN ", "/var/lib/", "10.0.")


def digest_of(text):
    return hashlib.sha256(text.encode()).hexdigest()


def release(name):
    return "sha-" + SHAS[name]


def config(name):
    return dict(version="cfg-" + name.lower(), digest=digest_of("config" + name))


def host_baseline(name="A", generation=1, **changes):
    row = dict(schemaVersion=1, createdAt=CREATED, source="lab-host", environment="cd-lab",
               hostAlias="lab-host", hostKeyVersion=1, generation=generation, stableVersion=release(name),
               config=config(name), databaseVersion="20261218-generation-task",
               volumeFingerprint="sha256:" + digest_of("volumes"),
               health=dict(at=CREATED, result="PASS"), lastOperation=None, operationState="CLOSED",
               private=dict(hostname="lab-host.internal", root="/var/lib/codegen"))
    row.update(changes)
    return row


def data_operations():
    item = dict(environment="cd-lab", impact="维护窗口内暂停写入", recovery="恢复切换前稳定版本")
    return [dict(item, resource="table:app", scope="all-rows", access="backup-read"),
            dict(item, resource="redis:quota", scope=rq.REDIS_SCOPE, access="backup-read"),
            dict(item, resource="volume:code_deploy", scope="manifest", access="reconcile-read"),
            dict(item, resource="table:app", scope="restore-zone", access="isolated-restore"),
            dict(item, resource="table:user", scope="test-account", access="probe-write")]


def fields(base, action="deploy", target="B", mode="team", **changes):
    exported = bl.export(base)
    row = dict(schemaVersion=1, createdAt=CREATED,
               source=dict(repositoryId=RID, runId=RUN, workflow=rq.WORKFLOW, sha=SHAS["C"], attempt=1),
               requestId=RID + "-" + RUN, initiator=dict(id=INITIATOR, login="lab-initiator"),
               action=action, environment=dict(id=ENV_ID, name="cd-lab", hostAlias="lab-host", hostKeyVersion=1),
               expectedBaseline=bl.expectation(exported),
               target=dict(releaseId=release(target), manifestDigest=digest_of("manifest" + target),
                           backend="sha256:" + digest_of("backend" + target),
                           frontend="sha256:" + digest_of("frontend" + target)),
               recoveryTarget=dict(releaseId=exported["stableVersion"], config=exported["config"],
                                   permit="RETURN_ONCE", checks=["containers", "data", "business"]),
               config=config(target), dataOperations=data_operations(), approvalMode=mode,
               approvalPolicyVersion="policy-1", incidentRef=None, waivedChecks=[],
               maintenanceWindow=dict(start=START, end=END),
               maintenance=dict(reason="升级到已登记版本", impact="生成与发布暂停", risk="切换失败时恢复原版",
                                unlockScope="仅解除本次维护限制"),
               digestRule=rq.RULE, expiresAt=EXPIRES)
    if action == "recover":
        row.update(incidentRef=dict(id="incident-1", digest=digest_of("incident")), recoveryTarget=None,
                   waivedChecks=[dict(probe="login.password", failure="HTTP_5XX")])
    row.update(changes)
    return row


def policy(mode="team"):
    if mode == "team":
        return dict(version="policy-1", environmentId=ENV_ID, mode="team", reviewers=[REVIEWER, SECOND],
                    owner=None, enabledRef=None)
    return dict(version="policy-1", environmentId=ENV_ID, mode="personal", reviewers=[INITIATOR],
                owner=INITIATOR, enabledRef="owner-enabled-1")


def run_identity(attempt=1):
    return dict(id=RUN, attempt=attempt, repositoryId=RID, workflow=rq.WORKFLOW, sha=SHAS["C"], branch="main")


def approved(reviewer=REVIEWER, state="approved", env=ENV_ID):
    return [dict(environmentId=env, state=state, reviewerId=reviewer)]


class AuditRepo:
    """Protected audit store. Each identity has exactly one capability."""
    WRITERS = {"archive": "bindings", "revocation": "revocations", "publish": "packages"}
    READERS = ("preaudit", "executor", "host")

    def __init__(self):
        self.bindings, self.events, self.packages, self.denied = {}, [], {}, 0
        self.available, self.healthy, self.version = True, True, "d" * 40

    def _writer(self, identity, area):
        if self.WRITERS.get(identity) != area:
            self.denied += 1
            raise PermissionError(identity + " cannot write " + area)

    def bind(self, identity, bound):
        self._writer(identity, "bindings")
        require(bound["requestId"] not in self.bindings, "binding already recorded")
        self.bindings[bound["requestId"]] = copy.deepcopy(bound)

    def revoke(self, identity, req, scope, operator, status="RECORDED"):
        self._writer(identity, "revocations")
        self.events.append(dict(sequence=len(self.events) + 1, requestId=req["requestId"], digest=req["digest"],
                                environmentId=req["environment"]["id"], scope=scope, operatorId=operator,
                                effectiveAt=NOW, status=status))

    def write_package(self, identity, name, digest):
        self._writer(identity, "packages")
        self.packages[name] = digest

    def snapshot(self, identity, now):
        require(identity in self.READERS, "unknown reader")
        return dict(available=self.available, healthy=self.healthy, version=self.version, readAt=now,
                    events=copy.deepcopy(self.events))


class Token:
    """Short-lived read identity. Expired and not renewable means stop, never reuse."""
    def __init__(self, role, renewable=True):
        self.role, self.valid, self.renewable, self.reads = role, True, renewable, 0

    def read(self, source):
        if not self.valid:
            require(self.renewable, self.role + " read identity expired")
            self.valid = True
        self.reads += 1
        return source()


class Host:
    """Intake model: pinned key, environment lock, persisted consumption, zero-change refusals."""
    def __init__(self, base, audit, token):
        require(token.role == "host", "host needs its own read identity")
        self.base, self.audit, self.token = base, audit, token
        self.lock, self.consumed, self.changes, self.refused = None, {}, 0, []

    def submit(self, presented_key, raw, archive_id, req_policy, approvals, run, now):
        alias = json.loads(raw)["environment"]["hostAlias"]
        if KEYS.get(alias) != presented_key:
            self.refused.append("host identity")
            raise ValueError("host identity")
        try:
            bound = self.token.read(lambda: self.audit.bindings[json.loads(raw)["requestId"]])
            req = rq.verify_binding(raw, bound, archive_id)
            if req["requestId"] in self.consumed:
                require(self.consumed[req["requestId"]] == req["digest"], "request conflict")
                return "ALREADY_ACCEPTED"
            bl.check_request(req, bl.export(self.base))
            log = self.token.read(lambda: self.audit.snapshot("host", now))
            review = rv.decide(req, bound, run, approvals, req_policy, log, now)
            require(rv.allowed(req, review, "admit", now), "not authorised")
            require(self.lock is None, "environment busy")
        except Exception as error:
            self.refused.append(str(error))
            raise
        self.lock = req["requestId"]
        self.consumed[req["requestId"]] = req["digest"]
        self.changes += 1
        return "ACCEPTED"

    def step(self, req, req_policy, approvals, run, now):
        """A post-admission host step re-reads authority without falling back to cache."""
        try:
            bound = self.token.read(lambda: self.audit.bindings[req["requestId"]])
            log = self.token.read(lambda: self.audit.snapshot("host", now))
            review = rv.decide(req, bound, run, approvals, req_policy, log, now)
            require(rv.allowed(req, review, "switch", now), "not authorised")
        except Exception as error:
            self.refused.append(str(error))
            raise
        self.changes += 1
        return "SWITCHED"


class Executor:
    """Approved job model. Authority is re-read before the credential and before connecting."""
    def __init__(self, audit, token):
        require(token.role == "executor", "executor needs its own read identity")
        self.audit, self.token = audit, token
        self.credential_reads = self.connections = 0
        self.log = []

    def gate(self, req, bound, run, approvals, req_policy, stage, now):
        log = self.token.read(lambda: self.audit.snapshot("executor", now))
        review = rv.decide(req, bound, run, approvals, req_policy, log, now)
        ok = rv.allowed(req, review, stage, now)
        self.log.append(f"{stage} {review['decision']} {review['revocation']}")
        return ok

    def run(self, host, raw, archive_id, req_policy, approvals, run, now, key=None):
        req = rq.parse(raw)
        try:
            bound = self.token.read(lambda: self.audit.bindings[req["requestId"]])
            if not self.gate(req, bound, run, approvals, req_policy, "credential", now):
                return "BLOCKED"
            self.credential_reads += 1
            if not self.gate(req, bound, run, approvals, req_policy, "connect", now):
                return "BLOCKED"
        except (ValueError, KeyError):
            self.log.append("blocked before credential")
            return "BLOCKED"
        self.connections += 1
        return host.submit(key or KEYS["lab-host"], raw, archive_id, req_policy, approvals, run, now)


def stage(base=None, **changes):
    """Finalise, archive and bind one request using a dedicated preaudit read identity."""
    base = base or host_baseline()
    audit = AuditRepo()
    preaudit = Token("preaudit")
    exported = preaudit.read(lambda: bl.export(base))
    require(preaudit.reads == 1 and "private" not in exported)
    req = rq.build(fields(base, **changes))
    raw = rq.encode(req)
    archive_id = "880001"
    audit.bind("archive", rq.binding(req, archive_id, hashlib.sha256(raw).hexdigest()))
    return base, audit, req, raw, archive_id


def clean(lines):
    text = "\n".join(lines)
    return not any(marker in text for marker in SENSITIVE)


def run(lab):
    blocked = count = 0

    def expect_block(result):
        nonlocal blocked
        require(result == "BLOCKED")
        blocked += 1

    # Pending approval, rejection, self approval, forged reviewer, rerun: zero credentials or connections.
    for approvals, run_id in (([], run_identity()), (approved(state="rejected"), run_identity()),
                              (approved(INITIATOR), run_identity()), (approved("999"), run_identity()),
                              (approved(), run_identity(2))):
        base, audit, req, raw, archive = stage()
        executor = Executor(audit, Token("executor"))
        host = Host(base, audit, Token("host"))
        expect_block(executor.run(host, raw, archive, policy(), approvals, run_id, NOW))
        require(executor.credential_reads == executor.connections == host.changes == 0)
        count += 1

    # T02-A: audit read identity removed after approval. T02-B (pre-connect): expired and non-renewable.
    for breaker in ("unavailable", "expired"):
        base, audit, req, raw, archive = stage()
        exec_token = Token("executor", renewable=False)
        if breaker == "unavailable":
            audit.available = False
        else:
            exec_token.valid = False
        executor, host = Executor(audit, exec_token), Host(base, audit, Token("host"))
        expect_block(executor.run(host, raw, archive, policy(), approved(), run_identity(), NOW))
        require(executor.credential_reads == 0 and executor.connections == 0 and host.changes == 0)
        count += 1

    # Approved request: one credential read, one connection, one accepted change; separate read tokens.
    base, audit, req, raw, archive = stage()
    exec_token, host_token = Token("executor"), Token("host", renewable=False)
    executor, host = Executor(audit, exec_token), Host(base, audit, host_token)
    require(executor.run(host, raw, archive, policy(), approved(), run_identity(), NOW) == "ACCEPTED")
    require(executor.credential_reads == executor.connections == host.changes == 1)
    require(exec_token.reads == 3 and host_token.reads == 2)
    # Replay returns the existing record without a second change.
    require(host.submit(KEYS["lab-host"], raw, archive, policy(), approved(), run_identity(), NOW) == "ALREADY_ACCEPTED")
    require(host.changes == 1)
    # T02-B (post-admission): host read token expires without renewal -> zero further changes.
    host_token.valid = False
    try:
        host.step(req, policy(), approved(), run_identity(), NOW)
        raise AssertionError("cached authority used after host token expired")
    except ValueError:
        blocked += 1
    require(host.changes == 1)
    count += 1

    # Wrong host key: refused before any host evidence read or change.
    base, audit, req, raw, archive = stage()
    host_token = Token("host")
    host = Host(base, audit, host_token)
    try:
        Executor(audit, Token("executor")).run(host, raw, archive, policy(), approved(), run_identity(), NOW,
                                               key="SHA256:forged")
        raise AssertionError("forged host accepted")
    except ValueError:
        blocked += 1
    require(host.changes == 0 and host_token.reads == 0)
    count += 1

    # Archive replacement, unreadable evidence and invalid evidence on host: all refused.
    for reason in ("replaced_archive", "unreadable_evidence", "invalid_evidence"):
        base, audit, req, raw, archive = stage()
        host_token = Token("host", renewable=False)
        host = Host(base, audit, host_token)
        sent_archive = "880099" if reason == "replaced_archive" else archive
        if reason == "unreadable_evidence":
            host_token.valid = False
        elif reason == "invalid_evidence":
            audit.healthy = False
        try:
            host.submit(KEYS["lab-host"], raw, sent_archive, policy(), approved(), run_identity(), NOW)
            raise AssertionError(reason + " accepted")
        except ValueError:
            blocked += 1
        require(host.changes == 0)
        count += 1

    # Concurrent deploy and rollback on one environment: at most one enters change.
    base, audit, deploy, raw_deploy, archive = stage()
    host = Host(base, audit, Token("host"))
    rollback = rq.build(fields(base, action="rollback", target="C", source=dict(
        repositoryId=RID, runId="4243", workflow=rq.WORKFLOW, sha=SHAS["C"], attempt=1), requestId=RID + "-4243"))
    raw_rollback = rq.encode(rollback)
    audit.bind("archive", rq.binding(rollback, "880002", hashlib.sha256(raw_rollback).hexdigest()))
    rollback_run = dict(run_identity(), id="4243")
    require(host.submit(KEYS["lab-host"], raw_deploy, archive, policy(), approved(), run_identity(), NOW) == "ACCEPTED")
    try:
        host.submit(KEYS["lab-host"], raw_rollback, "880002", policy(), approved(), rollback_run, NOW)
        raise AssertionError("second change accepted")
    except ValueError:
        blocked += 1
    require(host.changes == 1)
    count += 1

    # A -> B -> A: same version, new generation. The first approval no longer matches.
    base, audit, req, raw, archive = stage()
    returned = bl.advance(bl.advance(base, release("B"), config("B"), req["requestId"], NOW),
                          release("A"), config("A"), RID + "-4250", NOW)
    host = Host(returned, audit, Token("host"))
    try:
        host.submit(KEYS["lab-host"], raw, archive, policy(), approved(), run_identity(), NOW)
        raise AssertionError("stale approval reused")
    except ValueError:
        blocked += 1
    require(host.changes == 0 and returned["stableVersion"] == base["stableVersion"])
    count += 1

    # T02-F: read identities and cross-role writers cannot write outside their own capability.
    audit = AuditRepo()
    attempts = [(i, lambda who=i: audit.bind(who, {"requestId": "x"})) for i in (*AuditRepo.READERS, "revocation")]
    attempts += [(i, lambda who=i: audit.revoke(who, req, "ALL", REVIEWER)) for i in (*AuditRepo.READERS, "archive")]
    attempts += [(i, lambda who=i: audit.write_package(who, "backend", "sha256:" + "0" * 64))
                 for i in (*AuditRepo.READERS, "archive", "revocation")]
    for _, action in attempts:
        try:
            action()
            raise AssertionError("cross-role write succeeded")
        except PermissionError:
            blocked += 1
    require(audit.denied == len(attempts) and not audit.bindings and not audit.events and not audit.packages)
    count += 1

    require(clean(executor.log + host.refused))
    require(not clean(["-----BEGIN OPENSSH PRIVATE KEY-----"]))
    from cd_lab import approval_flow
    flow_report = approval_flow.run_report(lab.base)
    require(tuple(flow_report["subscenarios"]) == approval_flow.SUBSCENARIOS)
    require(flow_report["unauthorizedOps"] == 0 and flow_report["legalPreflights"] == 1)
    # Clean temporary lab subdirectories created by approval_flow so lab.clean() stays strict.
    import shutil
    for child in list(lab.base.iterdir()):
        if child not in lab.owned:
            shutil.rmtree(child)
    return {"count": count + len(flow_report["subscenarios"]), "blocked": blocked}

"""Change request (data-model sections 1, 2 and 5).

The request is finalised before review. Pre-audit, the approved job and the host each
re-parse the archived bytes with parse() and recompute the digest independently.
The digest proves content equality only; authority still comes from review.py.
"""
import copy
import hashlib
import re
from datetime import datetime, timedelta, timezone

from . import jcs
from .records import require

RULE = "jcs-v1"
WORKFLOW = ".github/workflows/deploy.yml"
ACTIONS = ("deploy", "rollback", "recover")
ENVIRONMENTS = ("production", "cd-lab")
MODES = ("team", "personal")
# Backup, isolated restore, full reconciliation and dedicated probes keep separate bounds.
ACCESS = ("backup-read", "isolated-restore", "reconcile-read", "probe-write")
FAILURES = ("HTTP_4XX", "HTTP_5XX", "TIMEOUT", "CONTENT_MISMATCH")
PERMITS = ("RETURN_ONCE",)
DATA_ITEM = ("environment", "resource", "scope", "access", "impact", "recovery")
REDIS_SCOPE = "instance:whole"
RECOVERY_BUDGET = timedelta(seconds=600)
FIELDS = {"schemaVersion", "createdAt", "source", "requestId", "initiator", "action", "environment",
          "expectedBaseline", "target", "recoveryTarget", "config", "dataOperations", "approvalMode",
          "approvalPolicyVersion", "incidentRef", "waivedChecks", "maintenanceWindow", "maintenance",
          "digestRule", "expiresAt", "digest"}
TIME = "%Y-%m-%dT%H:%M:%SZ"

_ID = re.compile(r"[1-9][0-9]{0,19}")
_SHA = re.compile(r"[0-9a-f]{40}")
_HEX = re.compile(r"[0-9a-f]{64}")
_IMAGE = re.compile(r"sha256:[0-9a-f]{64}")
_RELEASE = re.compile(r"sha-[0-9a-f]{40}")
_ALIAS = re.compile(r"[a-z][a-z0-9-]{0,31}")
_LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
_RESOURCE = re.compile(r"(table|volume|redis):[a-z][a-z0-9_]{0,63}")
_SCOPE = re.compile(r"[a-z0-9][a-z0-9_.:-]{0,63}")
_PROBE = re.compile(r"(login|frontend|api)\.[a-z0-9-]{1,48}")


def _keys(row, keys, code="request fields"):
    require(type(row) is dict and set(row) == set(keys), code)
    return row


def _match(pattern, value, code):
    require(type(value) is str and pattern.fullmatch(value), code)
    return value


def _positive(value, code):
    require(type(value) is int and 0 < value <= jcs.MAX_INT, code)
    return value


def _text(value, code="text"):
    # Free text is shown to reviewers. No control characters, links or paths to hosts.
    require(type(value) is str and 0 < len(value.strip()) and len(value) <= 200, code)
    require(not any(ord(c) < 32 or ord(c) == 127 for c in value), code)
    require("://" not in value and "\\" not in value, code)
    return value


def parse_time(value, code="time"):
    require(type(value) is str, code)
    try:
        moment = datetime.strptime(value, TIME).replace(tzinfo=timezone.utc)
    except ValueError:
        raise ValueError(code) from None
    require(moment.strftime(TIME) == value, code)
    return moment


def _set(items, code):
    """Sets sort by canonical bytes, so reordering keeps the digest. Duplicates are refused."""
    require(type(items) is list, code)
    ordered = sorted(items, key=jcs.canonical)
    require(len({jcs.canonical(i) for i in ordered}) == len(ordered), code + " duplicate")
    return ordered


def normalize(fields):
    row = copy.deepcopy(fields)
    require(type(row) is dict)
    for name in ("dataOperations", "waivedChecks"):
        if name in row:
            row[name] = _set(row[name], name)
    return row


def compute(fields):
    row = normalize(fields)
    row.pop("digest", None)
    return jcs.digest(row)


def _data_operations(items, environment):
    require(0 < len(items) <= 32, "data scope missing")
    seen = set()
    for item in items:
        _keys(item, DATA_ITEM, "data scope incomplete")
        require(item["environment"] == environment, "data scope environment")
        resource = _match(_RESOURCE, item["resource"], "data scope resource")
        scope = _match(_SCOPE, item["scope"], "data scope range")
        require(item["access"] in ACCESS, "data scope access")
        _text(item["impact"], "data scope impact")
        _text(item["recovery"], "data scope recovery")
        if resource.startswith("redis:"):
            require(scope == REDIS_SCOPE, "redis requires a whole exclusive instance")
        pair = (resource, item["access"])
        require(pair not in seen, "data scope conflict")
        seen.add(pair)


def _waivers(req):
    if req["action"] != "recover":
        require(req["incidentRef"] is None and req["waivedChecks"] == [], "waivers outside recover")
        return
    ref = _keys(req["incidentRef"], ("id", "digest"), "incident reference")
    _match(_SCOPE, ref["id"], "incident reference")
    _match(_HEX, ref["digest"], "incident reference")
    require(0 < len(req["waivedChecks"]) <= 16, "waivers missing")
    for item in req["waivedChecks"]:
        _keys(item, ("probe", "failure"), "waiver fields")
        _match(_PROBE, item["probe"], "waiver probe")
        require(item["failure"] in FAILURES, "waiver failure class")


def _recovery(req):
    target = req["recoveryTarget"]
    if target is None:
        # Only recover defaults to no return permit. Normal operations always keep one.
        require(req["action"] == "recover", "recovery target missing")
        return
    _keys(target, ("releaseId", "config", "permit", "checks"), "recovery target fields")
    require(target["releaseId"] == req["expectedBaseline"]["version"], "recovery target must be the prior version")
    _config(target["config"])
    require(target["permit"] in PERMITS, "recovery permit")
    checks = target["checks"]
    require(type(checks) is list and 0 < len(checks) <= 16, "recovery checks")
    require(all(type(c) is str and _SCOPE.fullmatch(c) for c in checks), "recovery checks")
    require(len(set(checks)) == len(checks), "recovery checks duplicate")


def _config(config):
    _keys(config, ("version", "digest"), "config")
    _match(_SCOPE, config["version"], "config version")
    _match(_HEX, config["digest"], "config digest")


def validate(fields):
    """Full validation of a finalised request. Returns the normalised copy."""
    req = normalize(fields)
    _keys(req, FIELDS)
    require(type(req["schemaVersion"]) is int and req["schemaVersion"] == 1, "schema version")
    require(req["digestRule"] == RULE, "unknown digest rule")
    created = parse_time(req["createdAt"], "createdAt")
    src = _keys(req["source"], ("repositoryId", "runId", "workflow", "sha", "attempt"), "source")
    _match(_ID, src["repositoryId"], "source repository")
    _match(_ID, src["runId"], "source run")
    require(src["workflow"] == WORKFLOW, "source workflow")
    _match(_SHA, src["sha"], "source commit")
    require(type(src["attempt"]) is int and src["attempt"] == 1, "rerun attempt")
    require(req["requestId"] == src["repositoryId"] + "-" + src["runId"], "request id")
    who = _keys(req["initiator"], ("id", "login"), "initiator")
    _match(_ID, who["id"], "initiator")
    _match(_LOGIN, who["login"], "initiator")
    require(req["action"] in ACTIONS, "action")
    env = _keys(req["environment"], ("id", "name", "hostAlias", "hostKeyVersion"), "environment")
    _match(_ID, env["id"], "environment id")
    require(env["name"] in ENVIRONMENTS, "environment name")
    _match(_ALIAS, env["hostAlias"], "host alias")
    _positive(env["hostKeyVersion"], "host key version")
    base = _keys(req["expectedBaseline"], ("version", "generation", "volumeFingerprint"), "baseline")
    _match(_RELEASE, base["version"], "baseline version")
    _positive(base["generation"], "baseline generation")
    _match(_IMAGE, base["volumeFingerprint"], "baseline volumes")
    target = _keys(req["target"], ("releaseId", "manifestDigest", "backend", "frontend"), "target")
    _match(_RELEASE, target["releaseId"], "target version")
    _match(_HEX, target["manifestDigest"], "target manifest")
    _match(_IMAGE, target["backend"], "target backend")
    _match(_IMAGE, target["frontend"], "target frontend")
    require(target["releaseId"] != base["version"], "target equals current version")
    _config(req["config"])
    _data_operations(req["dataOperations"], env["name"])
    require(req["approvalMode"] in MODES, "approval mode")
    _match(_SCOPE, req["approvalPolicyVersion"], "approval policy version")
    _waivers(req)
    _recovery(req)
    window = _keys(req["maintenanceWindow"], ("start", "end"), "window")
    start, end = parse_time(window["start"], "window"), parse_time(window["end"], "window")
    expires = parse_time(req["expiresAt"], "expiresAt")
    require(created < start < end <= expires, "window order")
    require(end - start >= RECOVERY_BUDGET, "window shorter than the recovery budget")
    info = _keys(req["maintenance"], ("reason", "impact", "risk", "unlockScope"), "maintenance")
    for name in info:
        _text(info[name], "maintenance " + name)
    _match(_HEX, req["digest"], "digest")
    require(req["digest"] == compute(req), "digest mismatch")
    return req


def build(fields):
    row = normalize(fields)
    row["digest"] = compute(row)
    return validate(row)


def encode(req):
    """Archive bytes. The archive is the only form handed to reviewers and the host."""
    return jcs.canonical(validate(req))


def parse(raw):
    return validate(jcs.loads(raw))


def binding(req, archive_id, archive_sha256):
    """Recorded by the protected archive job before review, outside the request digest."""
    req = validate(req)
    _match(_ID, archive_id, "archive id")
    _match(_HEX, archive_sha256, "archive checksum")
    return dict(requestId=req["requestId"], runId=req["source"]["runId"], attempt=1,
                environmentId=req["environment"]["id"], archiveId=archive_id,
                archiveSha256=archive_sha256, digest=req["digest"])


def verify_binding(raw, bound, archive_id):
    """Every party checks the archive bytes, the binding and the recomputed digest."""
    _keys(bound, ("requestId", "runId", "attempt", "environmentId", "archiveId", "archiveSha256", "digest"),
          "binding fields")
    require(bound["archiveId"] == archive_id, "archive replaced")
    require(hashlib.sha256(raw).hexdigest() == bound["archiveSha256"], "archive replaced")
    req = parse(raw)
    require(binding(req, archive_id, bound["archiveSha256"]) == bound, "binding mismatch")
    return req


def expired(req, now):
    return parse_time(now, "now") >= parse_time(req["expiresAt"])


def summary(req):
    """Approval page text. Only aliases, versions and digests; private identifiers stay on the host."""
    req = validate(req)
    env, base, target = req["environment"], req["expectedBaseline"], req["target"]
    recovery = req["recoveryTarget"]
    return {
        "申请号": req["requestId"],
        "动作": req["action"],
        "环境": f"{env['name']} ({env['id']}) · {env['hostAlias']} 公钥 v{env['hostKeyVersion']}",
        "原版本": f"{base['version']} · 代次 {base['generation']}",
        "目标": f"{target['releaseId']} · 清单 {target['manifestDigest']}",
        "配置": f"{req['config']['version']} · {req['config']['digest']}",
        "审批模式": f"{req['approvalMode']} · 策略 {req['approvalPolicyVersion']}",
        "维护窗口": f"{req['maintenanceWindow']['start']} ~ {req['maintenanceWindow']['end']}",
        "数据范围": [f"{i['environment']} {i['resource']} {i['scope']} {i['access']} · 影响 {i['impact']} · 恢复 {i['recovery']}"
                 for i in req["dataOperations"]],
        "恢复目标": "无返回许可" if recovery is None else f"{recovery['releaseId']} · {recovery['permit']}",
        "故障例外": [f"{w['probe']} {w['failure']}" for w in req["waivedChecks"]],
        "申请摘要": req["digest"],
        "过期时间": req["expiresAt"],
    }

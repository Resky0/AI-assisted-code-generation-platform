"""Environment baseline (data-model Baseline).

The host keeps the full record in its restricted directory. Pre-audit only ever reads the
redacted export. Version and generation are compared together, so A -> B -> A changes the
generation and an approval issued for the first A can never apply to the second.
"""
import copy
import re

from .records import require
from . import request as rq

STATES = ("CLOSED", "OPEN", "UNKNOWN")
HEALTH = ("PASS", "FAIL", "UNKNOWN")
FIELDS = {"schemaVersion", "createdAt", "source", "environment", "hostAlias", "hostKeyVersion",
          "generation", "stableVersion", "config", "databaseVersion", "volumeFingerprint",
          "health", "lastOperation", "operationState"}
# Host-only material: real host names, paths and container IDs. Never exported.
PRIVATE = "private"
_OPERATION = re.compile(r"[1-9][0-9]{0,19}-[1-9][0-9]{0,19}")


def validate(row, *, exported=True):
    keys = FIELDS if exported else FIELDS | {PRIVATE}
    require(type(row) is dict and set(row) == keys, "baseline fields")
    if not exported:
        require(type(row[PRIVATE]) is dict, "baseline private section")
    require(type(row["schemaVersion"]) is int and row["schemaVersion"] == 1, "baseline schema")
    rq.parse_time(row["createdAt"], "baseline createdAt")
    require(type(row["source"]) is str and row["source"].strip() not in ("", "UNKNOWN"), "baseline source")
    require(row["environment"] in rq.ENVIRONMENTS, "baseline environment")
    rq._match(rq._ALIAS, row["hostAlias"], "baseline host alias")
    rq._positive(row["hostKeyVersion"], "baseline host key")
    rq._positive(row["generation"], "baseline generation")
    rq._match(rq._RELEASE, row["stableVersion"], "baseline version")
    rq._config(row["config"])
    rq._match(rq._SCOPE, row["databaseVersion"], "baseline database version")
    rq._match(rq._IMAGE, row["volumeFingerprint"], "baseline volumes")
    health = rq._keys(row["health"], ("at", "result"), "baseline health")
    rq.parse_time(health["at"], "baseline health")
    require(health["result"] in HEALTH, "baseline health")
    require(row["lastOperation"] is None or (type(row["lastOperation"]) is str and
                                             _OPERATION.fullmatch(row["lastOperation"])), "baseline operation")
    require(row["operationState"] in STATES, "baseline operation state")
    return row


def export(row):
    """Redacted copy for pre-audit. The private section is removed, never copied."""
    validate(row, exported=False)
    out = {k: copy.deepcopy(v) for k, v in row.items() if k != PRIVATE}
    return validate(out)


def expectation(row):
    validate(row)
    return dict(version=row["stableVersion"], generation=row["generation"],
                volumeFingerprint=row["volumeFingerprint"])


def ready(row):
    """A baseline that may anchor a new request: present, closed and last seen healthy."""
    require(row is not None, "baseline missing")
    validate(row)
    require(row["operationState"] == "CLOSED", "baseline has an open or unknown operation")
    require(row["health"]["result"] == "PASS", "baseline health not proven")
    return row


def check_request(req, row):
    """Pre-audit, approved job and host all run this against their own copy."""
    req = rq.validate(req)
    ready(row)
    env = req["environment"]
    require(env["name"] == row["environment"], "baseline environment drift")
    require(env["hostAlias"] == row["hostAlias"] and env["hostKeyVersion"] == row["hostKeyVersion"],
            "host identity drift")
    require(req["expectedBaseline"] == expectation(row), "baseline drift")
    target = req["recoveryTarget"]
    if target is not None:
        require(target["releaseId"] == row["stableVersion"] and target["config"] == row["config"],
                "recovery target drift")
    return req


def advance(row, version, config, operation, at):
    """Successful switch or restore. Every one of them bumps the generation."""
    validate(row, exported=False)
    out = copy.deepcopy(row)
    out.update(stableVersion=version, config=copy.deepcopy(config), generation=row["generation"] + 1,
               lastOperation=operation, operationState="CLOSED", health=dict(at=at, result="PASS"))
    return validate(out, exported=False)

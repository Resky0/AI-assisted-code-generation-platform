"""Review decision and revocation state (data-model Review, deployment contract 1, 2, 5).

The approval comes from the GitHub environment review history of the one protected run.
Revocations come from the protected audit repository and are re-read before every gated
action. No cache can stand in for a fresh read. GitHub does not return approval times,
so a review only carries the time it was collected.
"""
import re
from datetime import timedelta

from .records import require
from . import request as rq

DECISIONS = ("APPROVED", "REJECTED", "PENDING", "EXPIRED")
REVOCATION = ("VALID", "SWITCH_REVOKED", "ALL_REVOKED", "UNKNOWN")
# Gated actions in execution order. Only recovery survives a switch-only revocation.
STAGES = ("credential", "connect", "admit", "switch", "recover", "open")
MAX_AGE = timedelta(seconds=5)
_COMMIT = re.compile(r"[0-9a-f]{40}")


def _ids(values, code):
    require(type(values) is list and values and len(set(values)) == len(values), code)
    for value in values:
        rq._match(rq._ID, value, code)
    return values


def validate_policy(policy):
    rq._keys(policy, ("version", "environmentId", "mode", "reviewers", "owner", "enabledRef"), "policy fields")
    rq._match(rq._SCOPE, policy["version"], "policy version")
    rq._match(rq._ID, policy["environmentId"], "policy environment")
    require(policy["mode"] in rq.MODES, "policy mode")
    _ids(policy["reviewers"], "policy reviewers")
    if policy["mode"] == "team":
        require(policy["owner"] is None and policy["enabledRef"] is None, "team policy")
        require(len(policy["reviewers"]) >= 2, "team policy needs a second reviewer")
    else:
        # Personal mode exists only after the owner enabled it on record. No per-run downgrade.
        rq._match(rq._ID, policy["owner"], "personal policy owner")
        rq._match(rq._SCOPE, policy["enabledRef"], "personal mode not enabled")
        require(policy["reviewers"] == [policy["owner"]], "personal policy reviewers")
    return policy


def _check_run(req, run):
    rq._keys(run, ("id", "attempt", "repositoryId", "workflow", "sha", "branch"), "run fields")
    src = req["source"]
    require(run["attempt"] == 1, "rerun cannot inherit approval")
    require(run["id"] == src["runId"] and run["repositoryId"] == src["repositoryId"], "run identity")
    require(run["workflow"] == src["workflow"] and run["sha"] == src["sha"], "run identity")
    require(run["branch"] == "main", "run branch")


def revocation_state(req, log, policy, now):
    """Returns (state, reference). Anything unreadable or contradictory is UNKNOWN."""
    unknown = ("UNKNOWN", None)
    if type(log) is not dict or set(log) != {"available", "healthy", "version", "readAt", "events"}:
        return unknown
    if log["available"] is not True or log["healthy"] is not True:
        return unknown
    if type(log["version"]) is not str or not _COMMIT.fullmatch(log["version"]):
        return unknown
    try:
        read = rq.parse_time(log["readAt"])
    except ValueError:
        return unknown
    current = rq.parse_time(now, "now")
    if not current - MAX_AGE <= read <= current:
        return unknown
    events = log["events"]
    if type(events) is not list:
        return unknown
    if [e.get("sequence") if type(e) is dict else None for e in events] != list(range(1, len(events) + 1)):
        return unknown
    state = "VALID"
    keys = {"sequence", "requestId", "digest", "environmentId", "scope", "operatorId", "effectiveAt", "status"}
    for event in events:
        if set(event) != keys:
            return unknown
        if event["requestId"] != req["requestId"]:
            continue
        if event["digest"] != req["digest"] or event["environmentId"] != req["environment"]["id"]:
            return unknown
        # Pending, failed or unidentified registrations block every new action.
        if event["status"] != "RECORDED" or event["operatorId"] not in policy["reviewers"]:
            return unknown
        if event["scope"] == "ALL" or req["recoveryTarget"] is None:
            state = "ALL_REVOKED"
        elif event["scope"] == "SWITCH":
            state = "ALL_REVOKED" if state == "ALL_REVOKED" else "SWITCH_REVOKED"
        else:
            return unknown
    return state, dict(version=log["version"], checkedAt=log["readAt"])


def decide(req, bound, run, approvals, policy, log, now):
    """Builds the Review record for one request. Raises on impersonation or identity errors."""
    req = rq.validate(req)
    require(bound["digest"] == req["digest"] and bound["requestId"] == req["requestId"], "binding mismatch")
    require(bound["runId"] == req["source"]["runId"] and bound["attempt"] == 1, "binding mismatch")
    require(bound["environmentId"] == req["environment"]["id"], "binding mismatch")
    _check_run(req, run)
    validate_policy(policy)
    require(policy["version"] == req["approvalPolicyVersion"], "approval policy unknown")
    require(policy["environmentId"] == req["environment"]["id"], "approval policy environment")
    require(policy["mode"] == req["approvalMode"], "approval mode changed")
    if policy["mode"] == "personal":
        require(req["initiator"]["id"] == policy["owner"], "personal mode belongs to its owner")
    require(type(approvals) is list, "approvals")
    mine = []
    for item in approvals:
        rq._keys(item, ("environmentId", "state", "reviewerId"), "approval fields")
        require(item["state"] in ("approved", "rejected"), "approval state")
        if item["environmentId"] == req["environment"]["id"]:
            mine.append(item)
    reviewers = sorted({i["reviewerId"] for i in mine if i["state"] == "approved"})
    for reviewer in reviewers:
        require(reviewer in policy["reviewers"], "reviewer not designated")
        if policy["mode"] == "team":
            require(reviewer != req["initiator"]["id"], "self approval")
    if rq.expired(req, now):
        decision = "EXPIRED"
    elif any(i["state"] == "rejected" for i in mine):
        decision = "REJECTED"
    elif reviewers:
        decision = "APPROVED"
    else:
        decision = "PENDING"
    state, ref = revocation_state(req, log, policy, now)
    return dict(kind="Review", schemaVersion=1, createdAt=now, source="environment-review-history",
                digest=req["digest"], runId=run["id"], attempt=run["attempt"],
                environmentId=req["environment"]["id"], reviewerIds=reviewers, decision=decision,
                evidence=f"https://api.github.com/repositories/{run['repositoryId']}/actions/runs/{run['id']}/approvals",
                collectedAt=now, revocation=state, revocationRef=ref)


def allowed(req, review, stage, now):
    """Checked before every gated action with a review built from a fresh revocation read."""
    require(stage in STAGES, "stage")
    if review["digest"] != req["digest"] or review["decision"] != "APPROVED" or rq.expired(req, now):
        return False
    if review["collectedAt"] != now:
        return False
    if review["revocation"] == "VALID":
        if stage == "switch":
            moment = rq.parse_time(now, "now")
            window = req["maintenanceWindow"]
            return rq.parse_time(window["start"]) <= moment and \
                moment + rq.RECOVERY_BUDGET <= rq.parse_time(window["end"])
        return True
    return review["revocation"] == "SWITCH_REVOKED" and stage == "recover"

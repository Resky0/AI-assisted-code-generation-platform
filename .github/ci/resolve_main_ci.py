"""Only a successful main push can authorize the two subsequent write jobs."""
import json
import os
from pathlib import Path
import subprocess
import time

from artifacts import api, tested, API
from cd.evidence import REPO, RID, revision, validate_run
from cd.records import require
from cd.release import PUBLISH_WORKFLOW
from delivery_errors import fail, stage


def wait_ci(poll, now=time.monotonic, sleep=time.sleep):
    deadline = now() + 7200
    while True:
        result = poll()
        remaining = deadline - now()
        if result is not None and remaining >= 0:
            return result
        if remaining <= 0:
            raise TimeoutError("main CI not complete after 120 minutes")
        sleep(min(30, remaining))


def trusted_context():
    require(os.environ.get("CD_PUBLISH_ENABLED") == "true", "CD_DISABLED")
    require(os.environ.get("GITHUB_WORKFLOW_REF") == f"{REPO}/{PUBLISH_WORKFLOW}@refs/heads/main", "CD_SOURCE")
    require(os.environ["GITHUB_REPOSITORY"] == REPO and int(os.environ["GITHUB_REPOSITORY_ID"]) == RID)
    require(os.environ["GITHUB_REF"] == "refs/heads/main")
    require(os.environ["GITHUB_EVENT_NAME"] in ("push", "workflow_dispatch"))
    sha = revision(os.environ["GITHUB_SHA"])
    return sha


def authorize_write():
    sha = trusted_context()
    for approved, current in (("APPROVED_RUN", "GITHUB_RUN_ID"), ("APPROVED_ATTEMPT", "GITHUB_RUN_ATTEMPT")):
        value = os.environ[current]
        require(value.isdecimal() and int(value) > 0 and value == os.environ.get(approved), "CD_STALE")
    require(os.environ.get("APPROVED_SHA") == sha, "CD_STALE")
    return sha


def main_sha():
    sha = trusted_context()
    require(api("/git/ref/heads/main")["object"]["sha"] == sha, "superseded main")
    return sha


def lookup():
    sha = main_sha()
    wf = api("/actions/workflows/ci.yml")
    require(wf["path"] == ".github/workflows/ci.yml" and wf["state"] == "active")
    data = api(f"/actions/workflows/{wf['id']}/runs?event=push&branch=main&head_sha={sha}&per_page=2")
    if data["total_count"] == 0:
        return None
    require(data["total_count"] == len(data["workflow_runs"]) == 1, "ambiguous CI")
    run = data["workflow_runs"][0]
    if run["status"] != "completed":
        return None
    require(run["conclusion"] == "success", "main CI failed")
    jobs = api(f"/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs?per_page=100")
    require(jobs["total_count"] == len(jobs["jobs"]))
    return validate_run(run, jobs["jobs"], sha, wf["id"])


def recheck():
    authorize_write()
    src = lookup()
    require(src and str(src["runId"]) == os.environ["TESTED_RUN"]
            and str(src["attempt"]) == os.environ["TESTED_ATTEMPT"], "CI attempt changed")
    with stage("CD_ARCHIVE"):
        return src, tested(src)


def final_check(ev):
    """No artifact transfer here. Re-read the run after all expensive checks."""
    sha = authorize_write()
    src = lookup()
    require(src and src["sourceSha"] == sha and
            all(src[k] == ev[k] for k in ("sourceSha", "repositoryId", "workflowId",
                                          "runId", "attempt", "checks")), "CD_STALE")
    # Reading the attempt's jobs may race with another rerun of the same commit.
    latest = api(f"/actions/runs/{src['runId']}")
    require(latest["run_attempt"] == src["attempt"] and latest["status"] == "completed"
            and latest["conclusion"] == "success" and latest["head_sha"] == sha, "CD_STALE")
    require(main_sha() == sha, "CD_STALE")


def check_environment():
    # Use the job's Actions read token. The administration token is for immutability only.
    path = "/environments/release-policy"
    environment = api(path)
    if "can_admins_bypass" in environment:
        require(environment["can_admins_bypass"] is False, "CD_POLICY")
    policy = environment["deployment_branch_policy"]
    require(policy and policy["custom_branch_policies"] is True and policy["protected_branches"] is False)
    data = api(path + "/deployment-branch-policies")
    require(data["total_count"] == len(data["branch_policies"]) == 1)
    rule = data["branch_policies"][0]
    require(rule["name"] == "main" and rule.get("type") == "branch")


def check_policy(token=None):
    # This endpoint requires Administration: read. Never grant administration write.
    token = token or os.environ.pop("CD_POLICY_READ_TOKEN", None)
    require(token, "missing read-only immutability probe")
    check_environment()
    raw = subprocess.check_output(["gh", "api", API + "/immutable-releases"],
                                  env={**os.environ, "GH_TOKEN": token}, stderr=subprocess.DEVNULL, timeout=15)
    require(json.loads(raw)["enabled"] is True, "immutable releases required")


def output(**kwargs):
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as stream:
        for key, value in kwargs.items():
            require("\n" not in str(value) and "\r" not in str(value))
            print(f"{key}={value}", file=stream)


def resolve():
    from register_release import Catalog
    from publish_pair import check_images
    trusted_context()
    with stage("CD_POLICY"):
        check_policy()
    src = wait_ci(lookup)
    sha = src["sourceSha"]
    catalog = Catalog()
    with stage("CD_RECORD"):
        old = catalog.get(sha)
    if old:
        require(all(old[0]["evidence"][k] == v for k, v in src.items()), "existing release conflict")
        check_images(*old)
        print("Already registered and verified", sha)
        output(publish="false")
        return
    with stage("CD_ARCHIVE"):
        tested(src)
    require(main_sha() == sha)
    output(publish="true", run=src["runId"], attempt=src["attempt"],
           approved_run=os.environ["GITHUB_RUN_ID"], approved_attempt=os.environ["GITHUB_RUN_ATTEMPT"],
           approved_sha=sha)


if __name__ == "__main__":
    try:
        resolve()
    except Exception as error:
        fail(error, "CD_CI")

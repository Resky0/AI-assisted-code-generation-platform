"""Check the exact PR commits, never untrusted branch names in a shell."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path


def validate(pr, repo, ancestor, released_tree, integrated):
    base, head = pr["base"], pr["head"]
    if head["repo"]["full_name"] != repo:
        raise ValueError("Open the PR from a task branch in this repository.")
    if base["ref"] == "dev":
        if not re.fullmatch(r"(feat|fix|chore|ci)/.+", head["ref"]):
            raise ValueError("Use a feat/, fix/, chore/ or ci/ branch targeting dev.")
        if not ancestor(base["sha"], head["sha"]):
            raise ValueError("Sync the task branch with the latest dev, then rerun the PR.")
    elif base["ref"] == "main":
        if head["ref"] != "dev":
            raise ValueError("Only dev can release to main.")
        if not released_tree(head["sha"]):
            raise ValueError("The release merge would differ from the tested dev tree.")
        if not integrated(head["sha"]):
            raise ValueError("Wait for the dev push CI on this exact SHA, then rerun this check.")
    else:
        raise ValueError("Unsupported target branch.")


def git_ok(*args):
    return subprocess.run(["git", *args], check=False).returncode == 0


def integrated(sha):
    repo = os.environ["GITHUB_REPOSITORY"]
    url = f"repos/{repo}/actions/workflows/ci.yml/runs?branch=dev&event=push&head_sha={sha}&per_page=1"
    runs = json.loads(subprocess.check_output(["gh", "api", url]))["workflow_runs"]
    if not runs:
        return False
    run = runs[0]
    if not (run["head_sha"] == sha and run["event"] == "push" and run["head_branch"] == "dev"
            and run["status"] == "completed" and run["conclusion"] == "success"):
        return False
    jobs = json.loads(subprocess.check_output(
        ["gh", "api", f"repos/{repo}/actions/runs/{run['id']}/jobs?per_page=100"]))["jobs"]
    return any(j["name"] == "Compose integration" and j["conclusion"] == "success" for j in jobs)


if __name__ == "__main__":
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    try:
        validate(event["pull_request"], os.environ["GITHUB_REPOSITORY"],
                 lambda base, head: git_ok("merge-base", "--is-ancestor", base, head),
                 lambda head: git_ok("diff", "--quiet", head, "HEAD"), integrated)
    except ValueError as error:
        sys.exit(f"::error::{error}")

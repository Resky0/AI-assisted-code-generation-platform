"""Validate a pair from one exact GitHub Actions attempt."""
import hashlib
import re
from .records import require, utc, validate

REPO = "Resky0/AI-assisted-code-generation-platform"
RID = 1142900911
SERVICES = ("backend", "frontend")
_INITIAL_CHECKS = ("Branch policy", "Java 21 / Unit tests and package", "Node 22 / Type check and build",
          "Docker / backend", "Docker / frontend", "Compose integration", "CI gate")
_INITIAL_SMOKE = ("html", "vue_project", "stream", "tools", "build", "preview", "publish", "cover")
PLATFORM = "linux/amd64"
CHECKS, SMOKE = _INITIAL_CHECKS, _INITIAL_SMOKE
# Issued versions retain their check sets. Extend this map for a new policy.
ARCHIVED_RULES = {version: (_INITIAL_CHECKS, _INITIAL_SMOKE, ("backend", "frontend"), "linux/amd64")
                  for version in (1, 2, 3)}


def positive(value):
    return type(value) is int and value > 0


def digest(value):
    return isinstance(value, str) and bool(re.fullmatch(r"sha256:[0-9a-f]{64}", value))


def revision(sha):
    require(isinstance(sha, str) and re.fullmatch("[0-9a-f]{40}", sha))
    return sha


def checksum(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def verify_file(path, expected):
    require(checksum(path) == expected, "archive checksum mismatch")


def select(artifacts, name):
    found = [a for a in artifacts if a["name"] == name]
    require(len(found) == 1, "missing or ambiguous artifact")
    a = found[0]
    require(positive(a["id"]) and a["expired"] is False and digest(a["digest"]), "expired or invalid artifact")
    return a


def validate_run(run, jobs, sha, workflow):
    require(run["repository"]["id"] == RID and run["repository"]["full_name"] == REPO)
    require(run["workflow_id"] == workflow and positive(workflow) and run["path"] == ".github/workflows/ci.yml")
    require(run["head_branch"] == "main" and run["event"] == "push" and run["head_sha"] == revision(sha))
    require(run["status"] == "completed" and run["conclusion"] == "success")
    require(positive(run["id"]) and positive(run["run_attempt"]))
    require(sorted(j["name"] for j in jobs) == sorted(CHECKS), "unexpected CI checks")
    for j in jobs:
        require(j["run_id"] == run["id"] and j["run_attempt"] == run["run_attempt"]
                and j["conclusion"] == "success", "incomplete CI attempt")
    return dict(repositoryId=RID, workflowId=workflow, runId=run["id"],
                attempt=run["run_attempt"], sourceSha=sha,
                checks={j["name"]: j["conclusion"] for j in jobs})


def validate_image(image, service, source):
    fields = {"sourceSha", "service", "runId", "attempt", "artifactId",
              "archiveDigest", "sha256", "imageId"}
    if "configDigest" in image:
        fields.update(("configDigest", "buildImageId"))
        require(digest(image.get("buildImageId")) and digest(image["configDigest"]))
    require(set(image) == fields)
    require(image["service"] == service and positive(image["artifactId"]))
    require(all(image[k] == source[k] for k in ("sourceSha", "runId", "attempt")))
    require(digest(image["imageId"]) and digest(image["archiveDigest"]))
    require(re.fullmatch("[a-f0-9]{64}", image["sha256"]))


def evidence(source, images, actual, smoke):
    result = dict(**source, schemaVersion=1, createdAt=utc(), source=REPO, platform=PLATFORM,
                  images=images, observed=actual, smoke=smoke, integration=True)
    validate_evidence(result, source["sourceSha"], complete=False)
    return result


def validate_evidence(ev, sha, *, complete=True, archive_version=None):
    checks, smoke, services, platform = (ARCHIVED_RULES[archive_version] if archive_version else
                                         (CHECKS, SMOKE, SERVICES, PLATFORM))
    fields = {"repositoryId", "workflowId", "sourceSha", "runId", "attempt", "platform",
              "schemaVersion", "createdAt", "source", "images", "observed", "smoke", "integration"}
    require(set(ev) == (fields | {"checks"} if complete else fields))
    validate(dict(kind="BuildEvidence", schemaVersion=ev["schemaVersion"], source=ev["source"],
                  createdAt=ev["createdAt"], data=ev["images"]), "BuildEvidence")
    require(ev["source"] == REPO)
    if complete:
        require(ev["checks"] == dict.fromkeys(checks, "success"))
    require(ev["repositoryId"] == RID and ev["sourceSha"] == revision(sha) and ev["platform"] == platform)
    require(all(positive(ev[k]) for k in ("workflowId", "runId", "attempt")))
    require(set(ev["images"]) == set(ev["observed"]) == set(services))
    for name, image in ev["images"].items():
        validate_image(image, name, ev)
        if archive_version:
            require(("configDigest" in image) == (archive_version >= 3), "CD_SCHEMA")
        require(ev["observed"][name] == image["imageId"], "container mismatch")
    require(len({v["artifactId"] for v in ev["images"].values()}) == len(services))
    require(ev["integration"] is True and set(ev["smoke"]) == set(smoke)
            and all(v is True for v in ev["smoke"].values()), "missing joint test evidence")

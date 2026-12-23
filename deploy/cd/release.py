"""A published pair is one immutable manifest plus its versioned configuration."""
import hashlib
import json
import re
from datetime import datetime
from .evidence import ARCHIVED_RULES, REPO, RID, digest, positive, revision, validate_evidence
from .records import require, utc

_ARCHIVED_PACKAGES = {v: {s: "ghcr.io/resky0/codegen-" + s for s in ("backend", "frontend")}
                      for v in (1, 2, 3)}
PACKAGES = _ARCHIVED_PACKAGES[3].copy()
PUBLISH_WORKFLOW = ".github/workflows/publish.yml"
# Freeze the original wire format. Future default changes cannot rewrite history.
_V1_COMPAT = {"migrations": ["20260702_ai_cost_control", "20261218_generation_task"],
          "layout": 1, "maintenanceProtocol": "unavailable", "minExecutor": "1.0"}


def encode(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def _v1_bundle():
    # Do not copy the working tree, .env or resolved Compose output.
    return encode({"schemaVersion": 1, "files": {
        "application.template.json": {"services": list(ARCHIVED_RULES[1][2]), "platform": "linux/amd64",
                                      "backendPort": 8123, "frontendPort": 80,
                                      "backendHealth": "/api/health/", "frontendHealth": "/healthz",
                                      "readOnlyPublishedFiles": True}}})


COMPAT = dict(_V1_COMPAT, migrations=list(_V1_COMPAT["migrations"]))


def config_bundle():
    return _v1_bundle()


def tag(sha):
    return "cd-" + revision(sha)


def _render(ev, digests, bundle, when, compatibility, publication, version):
    sha = ev["sourceSha"]
    validate_evidence(ev, sha, archive_version=version)
    services = _ARCHIVED_PACKAGES[version]
    require(set(digests) == set(services))
    # With containerd the runtime ID can itself be the OCI manifest digest.
    # Remote provenance is verified by Registry.push/pull, never inferred from ID inequality.
    require(all(digest(digests[s]) for s in services))
    ci = {k: ev[k] for k in ("workflowId", "runId", "attempt")}
    ci.update(checks=ev["checks"], verifiedAt=ev["createdAt"],
              url=f"https://github.com/{REPO}/actions/runs/{ev['runId']}/attempts/{ev['attempt']}")
    row = dict(schemaVersion=1, repositoryId=RID, sourceSha=sha, releaseId="sha-"+sha,
                source=REPO, createdAt=ev["createdAt"],
                tag=tag(sha), ci=ci, evidence=ev, compatibility=compatibility,
                configBundle=dict(name="config.json", files=sorted(json.loads(bundle)["files"]),
                                  sha256=hashlib.sha256(bundle).hexdigest()),
                images={s: dict(repository=_ARCHIVED_PACKAGES[version][s], digest=digests[s], platform=ev["platform"],
                                **ev["images"][s]) for s in services}, publishedAt=when)
    if publication is not None:
        require(set(publication) == {"workflow", "workflowId", "runId", "attempt", "event", "ref"})
        require(publication["workflow"] == PUBLISH_WORKFLOW and publication["ref"] == "refs/heads/main")
        require(publication["event"] in ("push", "workflow_dispatch"))
        require(all(positive(publication[k]) for k in ("workflowId", "runId", "attempt")))
        row.update(schemaVersion=version, publication=publication)
        if version == 3:
            row["preparedAt"] = row.pop("publishedAt")
    return row


def manifest(ev, digests, bundle, when=None, *, publication=None):
    require(bundle == config_bundle(), "unreviewed configuration")
    version = 1 if publication is None else (3 if "configDigest" in ev["images"]["backend"] else 2)
    require(PACKAGES == _ARCHIVED_PACKAGES[version], "CD_SCHEMA")
    row = _render(ev, digests, bundle, when or utc(), COMPAT.copy(), publication, version)
    validate_release(row, bundle, ev["sourceSha"])
    return row


def _read_v1(row, bundle):
    require(bundle == _v1_bundle() and row["compatibility"] == _V1_COMPAT)
    return _V1_COMPAT, None


def _read_v2(row, bundle):
    # Validate the archived template, never compare it to the current generator.
    config = json.loads(bundle)
    require(encode(config) == bundle and set(config) == {"schemaVersion", "files"})
    require(type(config["schemaVersion"]) is int and config["schemaVersion"] == 1)
    require(set(config["files"]) == {"application.template.json"})
    template = config["files"]["application.template.json"]
    require(set(template) == {"services", "platform", "backendPort", "frontendPort",
                              "backendHealth", "frontendHealth", "readOnlyPublishedFiles"})
    _, _, services, platform = ARCHIVED_RULES[row["schemaVersion"]]
    require(template["services"] == list(services) and template["platform"] == platform
            and template["readOnlyPublishedFiles"] is True)
    for service in services:
        port = template[service+"Port"]
        require(positive(port) and port <= 65535)
        require(re.fullmatch(r"/[a-zA-Z0-9_/-]{1,80}", template[service+"Health"]))
    compat = row["compatibility"]
    require(set(compat) == {"migrations", "layout", "maintenanceProtocol", "minExecutor"})
    migrations = compat["migrations"]
    require(isinstance(migrations, list) and migrations and len(set(migrations)) == len(migrations))
    require(all(re.fullmatch(r"[0-9]{8}_[a-z0-9_]+", m) for m in migrations))
    require(positive(compat["layout"]) and re.fullmatch(r"[a-z0-9._-]{1,40}", compat["maintenanceProtocol"]))
    require(re.fullmatch(r"[0-9]+\.[0-9]+(?:\.[0-9]+)?", compat["minExecutor"]))
    require(type(row.get("publication")) is dict, "CD_PROOF")
    return compat, row["publication"]


_READERS = {1: _read_v1, 2: _read_v2, 3: _read_v2}


def validate_release(row, bundle, sha):
    version = row.get("schemaVersion")
    require(type(version) is int and version in _READERS, "CD_SCHEMA")
    stamp = row.get("preparedAt" if version == 3 else "publishedAt")
    require(row["sourceSha"] == revision(sha) and stamp)
    compatibility, publication = _READERS[version](row, bundle)
    datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
    digests = {s: v["digest"] for s, v in row["images"].items()}
    expected = _render(row["evidence"], digests, bundle, stamp, compatibility, publication, version)
    require(encode(row) == encode(expected),
            "manifest does not match evidence")


def images_verified(row, bundle, sha, lookup):
    validate_release(row, bundle, sha)
    for service, image in row["images"].items():
        remote = lookup(service, image["digest"])
        if not digest(remote):
            return False
        if row["schemaVersion"] == 3:
            if remote != image["configDigest"]:
                return False
        elif image["imageId"] not in (remote, image["digest"]):
            return False
    return True


def delivery_status(row, bundle, sha, lookup=None, target=None):
    """Evaluate a catalog entry after provenance verification. No production access."""
    validate_release(row, bundle, sha)
    if lookup is None:
        return "REGISTERED"
    if row["schemaVersion"] not in (2, 3) or not images_verified(row, bundle, sha, lookup):
        return "BLOCKED"
    if target is None:
        return "VERIFIED"
    compat = row["compatibility"]
    if (type(target) is not dict or compat["maintenanceProtocol"] in ("unavailable", "unknown")
            or target.get("maintenanceProtocol") != compat["maintenanceProtocol"]
            or not positive(target.get("layout")) or target["layout"] != compat["layout"]
            or target.get("migrations") != compat["migrations"]):
        return "BLOCKED"
    executor = target.get("executor")
    if not isinstance(executor, str) or not re.fullmatch(r"[0-9]+\.[0-9]+(?:\.[0-9]+)?", executor):
        return "BLOCKED"
    def version(value):
        return tuple(map(int, (value.split(".")+["0"])[:3]))
    return "DEPLOYABLE" if version(executor) >= version(compat["minExecutor"]) else "BLOCKED"


def protected(sha, *, current, previous, pending):
    return sha in {current, previous, *pending}

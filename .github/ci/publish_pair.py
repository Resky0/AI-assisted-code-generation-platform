"""Push only verified candidates. No application code is executed here."""
import re
import json
from artifacts import artifacts, docker, inspect, load_pair, local
from cd.evidence import SERVICES, digest, validate_evidence
from cd.records import require
from cd.release import PACKAGES, encode, delivery_status
from delivery_errors import stage, fail
from resolve_main_ci import authorize_write, final_check, output, recheck


class Registry:
    def __init__(self, src, local_images=None, before_write=None):
        self.src = src
        self.local_images = local_images
        self.before_write = before_write

    def push(self, service, image):
        repo = PACKAGES[service]
        tag = f"{repo}:candidate-{image['sourceSha']}-{image['runId']}-{image['attempt']}"
        ref = local(service, self.src)
        loaded = self.local_images[service] if self.local_images else image
        require(loaded.get("configDigest") == image.get("configDigest"), "CD_IMAGE")
        require(inspect(ref, image["sourceSha"]) == loaded["imageId"])
        docker("tag", ref, tag)
        if self.before_write:
            self.before_write()
        log = docker("push", tag)
        values = re.findall(r"digest: (sha256:[a-f0-9]{64})", log)
        # Resolve the registry tag independently, even when Docker omits its digest summary.
        remote = docker("buildx", "imagetools", "inspect", tag)
        found = re.findall(r"^Digest:\s+(sha256:[a-f0-9]{64})\s*$", remote, re.MULTILINE)
        require(len(found) == 1 and (not values or values == found), "registry digest mismatch")
        return found[0]

    def pull(self, service, value):
        require(digest(value))
        ref = self.src.get("packages", PACKAGES)[service] + "@" + value
        docker("pull", "--platform", "linux/amd64", ref)
        inspect(ref, self.src["sourceSha"])
        manifest = json.loads(docker("buildx", "imagetools", "inspect", "--raw", ref))
        require(manifest["schemaVersion"] == 2 and "manifests" not in manifest, "CD_IMAGE")
        config = manifest["config"]["digest"]
        require(digest(config), "CD_IMAGE")
        return config


def push_pair(ev, registry):
    validate_evidence(ev, ev["sourceSha"])
    pair = {}
    for service in SERVICES:
        image = ev["images"][service]
        value = registry.push(service, image)
        require(digest(value) and registry.pull(service, value) == image.get("configDigest", image["imageId"]), "remote mismatch")
        pair[service] = value
    return pair


def check_images(row, bundle):
    sha = row["sourceSha"]
    with stage("CD_IMAGE"):
        packages = {s: image["repository"] for s, image in row["images"].items()}
        status = delivery_status(row, bundle, sha, Registry({"sourceSha": sha, "packages": packages}).pull)
        require(status == "VERIFIED", "CD_IMAGE")
        return status


def publish():
    authorize_write()
    src, ev = recheck()
    with stage("CD_ARCHIVE"):
        local_images = load_pair(src, artifacts(src), ev["images"])
    with stage("CD_IMAGE"):
        pair = push_pair(ev, Registry(src, local_images, lambda: final_check(ev)))
    final_check(ev)
    output(pair=encode(pair).decode())


if __name__ == "__main__":
    try:
        publish()
    except Exception as error:
        fail(error, "CD_CI")

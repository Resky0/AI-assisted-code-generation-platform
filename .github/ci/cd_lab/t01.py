"""Use the actual publication policy with memory-only transports."""
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
from copy import deepcopy
from _cd import ROOT
from cd.records import require
from cd.evidence import (RID, REPO, CHECKS, SERVICES, SMOKE, validate_evidence, evidence,
                         validate_run, verify_file)
from cd.release import manifest, config_bundle, images_verified, protected
from publish_pair import push_pair
from register_release import register
from compose_check import check_ownership


def attempt(sha, run_id=7):
    run = dict(repository={"id": RID, "full_name": REPO}, id=run_id, run_attempt=1,
               workflow_id=8, path=".github/workflows/ci.yml", head_sha=sha, head_branch="main",
               event="push", status="completed", conclusion="success")
    jobs = [dict(run_id=run_id, run_attempt=1, name=n, conclusion="success") for n in CHECKS]
    return run, jobs


def sample(sha, run_id=7, builds=None, *, modern=False):
    source = validate_run(*attempt(sha, run_id), sha, 8)
    checks = source.pop("checks")
    images = {}
    for i, service in enumerate(SERVICES):
        if builds is not None:
            builds.append((sha, service))
        digest = sha256((sha + service).encode()).hexdigest()
        images[service] = dict(service=service, runId=run_id, attempt=1, sourceSha=sha,
                               artifactId=run_id*10+i, sha256=digest, imageId="sha256:"+digest,
                               archiveDigest="sha256:"+sha256(digest.encode()).hexdigest())
        if modern:
            images[service].update(buildImageId="sha256:"+digest,
                                   configDigest="sha256:"+sha256(("config"+digest).encode()).hexdigest())
    return evidence(source, images, {s: images[s]["imageId"] for s in SERVICES},
                    {k: True for k in SMOKE}) | {"checks": checks}


class Catalog:
    def __init__(self):
        self.rows = {}

    def get(self, sha):
        return self.rows.get(sha)

    def create(self, row, bundle):
        sha = row["sourceSha"]
        require(sha not in self.rows)
        self.rows[sha] = (deepcopy(row), bundle)


class Registry:
    def __init__(self):
        self.store = {}
        self.fail = False

    def push(self, service, image):
        if self.fail and service == "frontend":
            raise ValueError("simulated incomplete push")
        digest = "sha256:" + sha256(image["imageId"].encode()).hexdigest()
        self.store[service, digest] = image.get("configDigest", image["imageId"])
        return digest

    def pull(self, service, digest):
        return self.store.get((service, digest))


def run(lab):
    blocked = 0
    builds = []
    catalog, registry = Catalog(), Registry()
    bundle = config_bundle()
    for i, sha in enumerate(lab.versions):
        ev = sample(sha, i+1, builds, modern=True)
        registry.fail = i == 1
        if registry.fail:
            try:
                push_pair(ev, registry)
            except ValueError:
                blocked += 1
            else:
                raise AssertionError("one-sided publication")
            require(catalog.get(sha) is None)
            registry.fail = False
        pair = push_pair(ev, registry)
        publication = dict(workflow=".github/workflows/publish.yml", workflowId=90,
                           runId=100+i, attempt=1, ref="refs/heads/main", event="push")
        row = manifest(ev, pair, bundle, publication=publication)
        register(catalog, row, bundle)
        require(images_verified(*catalog.get(sha), sha, registry.pull))
        if i == 1:
            register(catalog, row, bundle)
            require(catalog.get(sha)[0] == row)
    require(len(catalog.rows) == 3 and len(registry.store) == 6 and len(set(builds)) == len(builds) == 6)
    original = deepcopy(catalog.rows)
    first = lab.versions[0]
    image = catalog.get(first)[0]["images"]["backend"]
    del registry.store["backend", image["digest"]]
    require(not images_verified(*catalog.get(first), first, registry.pull))
    for version in lab.versions:
        require(protected(version, current=lab.versions[2], previous=lab.versions[1], pending=[first]))
    source, jobs = attempt(sha)
    for change in (dict(head_branch="dev"), dict(head_sha=first), dict(event="pull_request"),
                   dict(event="workflow_dispatch")):
        try:
            validate_run(source | change, jobs, sha, 8)
        except ValueError:
            blocked += 1
    for status in ("skipped", "failure", "cancelled"):
        try:
            validate_run(source, [*jobs[:-1], jobs[-1] | {"conclusion": status}], sha, 8)
        except ValueError:
            blocked += 1
    with TemporaryDirectory() as tmp:
        tampered = Path(tmp) / "image.tar"
        tampered.write_bytes(b"tampered")
        for reject in (
            lambda: verify_file(tampered, "a"*64),
            lambda: validate_evidence(ev | {"attempt": 99}, sha),
            lambda: validate_evidence(ev | {"sourceSha": first}, sha),
            lambda: validate_evidence(ev | {"observed": ev["observed"] | {"backend": image["imageId"]}}, sha),
            lambda: register(catalog, manifest(ev, pair | {"backend": image["digest"]}, bundle,
                                               publication=publication), bundle),
            lambda: check_ownership(lab.id, {"ci.run": "foreign"}, "other"),
            lambda: lab.clean([*lab.volumes, tampered]),
        ):
            try:
                reject()
            except ValueError:
                blocked += 1
            else:
                raise AssertionError("negative control accepted")
        require(tampered.read_bytes() == b"tampered")
    require(catalog.rows == original and blocked == 15)
    return {"count": len(catalog.rows), "builds": len(builds), "blocked": blocked}

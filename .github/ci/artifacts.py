"""Bounded Actions artifact transport and image identity checks."""
import argparse
import hashlib
import tarfile
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from _cd import ROOT
from cd.evidence import (REPO, PLATFORM, SERVICES, checksum, verify_file, validate_image,
                         validate_evidence, select, revision)
from cd.records import require
from cd.release import encode

API = f"repos/{REPO}"
LIMIT = 4 * 1024 ** 3


def gh(*args, **kwargs):
    kwargs.setdefault("timeout", 20)
    return subprocess.check_output(["gh", *args], stderr=subprocess.DEVNULL, **kwargs)


def api(path, *args, **kwargs):
    return json.loads(gh("api", API + path, *args, **kwargs))


def source():
    return dict(sourceSha=revision(os.environ["GITHUB_SHA"]), runId=int(os.environ["GITHUB_RUN_ID"]),
                attempt=int(os.environ["GITHUB_RUN_ATTEMPT"]), repositoryId=int(os.environ["GITHUB_REPOSITORY_ID"]))


def name(key, src):
    return f"{key}-{src['runId']}-{src['attempt']}"


def local(service, src):
    return "codegen-" + name(service, src) + ":" + revision(src["sourceSha"])


# Only the isolated Compose process pins the daemon. Registry jobs use their own Docker config.
_endpoint = None


def pin_engine(endpoint):
    global _endpoint
    require(_endpoint in (None, endpoint), "Docker endpoint changed")
    _endpoint = endpoint


def docker_command(*args):
    return ["docker", *(["--host", _endpoint] if _endpoint else []), *args]


def docker(*args):
    return subprocess.check_output(docker_command(*args), text=True, stderr=subprocess.DEVNULL,
                                   timeout=600).strip()


def inspect(ref, sha):
    item = json.loads(docker("image", "inspect", ref))[0]
    require(item["Os"] + "/" + item["Architecture"] == PLATFORM)
    require(item["Config"]["Labels"]["org.opencontainers.image.revision"] == sha)
    return item["Id"]


def config_digest(path, sha):
    """Read the exact image config bytes from a single docker save, without extracting paths."""
    with tarfile.open(path, "r:") as archive:
        def read(name):
            info = archive.getmember(name)
            require(info.isfile() and 0 < info.size <= 4 * 1024**2, "CD_IMAGE")
            return archive.extractfile(info).read()
        manifest = json.loads(read("manifest.json"))
        require(isinstance(manifest, list) and len(manifest) == 1, "CD_IMAGE")
        key = manifest[0]["Config"]
        data = read(key)
    value = hashlib.sha256(data).hexdigest()
    require(key in (value + ".json", "blobs/sha256/" + value), "CD_IMAGE")
    config = json.loads(data)
    require(config["os"] + "/" + config["architecture"] == PLATFORM, "CD_IMAGE")
    require(config["config"]["Labels"]["org.opencontainers.image.revision"] == sha, "CD_IMAGE")
    return "sha256:" + value


def loaded_identity(ref, sha, expected):
    # A graphdriver ID is a config digest. A containerd ID may be a manifest digest.
    image_id = inspect(ref, sha)
    if image_id != expected:
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"local.tar"
            docker("save", "--output", str(path), ref)
            require(config_digest(path, sha) == expected, "CD_IMAGE")
            require(inspect(ref, sha) == image_id, "CD_IMAGE")
    return image_id


def save(folder, service, src):
    folder.mkdir(parents=True, exist_ok=False)
    ref = local(service, src)
    image_id = inspect(ref, src["sourceSha"])
    tar = folder / "image.tar"
    docker("save", "--output", str(tar), ref)
    require(0 < tar.stat().st_size <= LIMIT)
    meta = {k: src[k] for k in ("runId", "attempt", "sourceSha")}
    meta.update(service=service, buildImageId=image_id, sha256=checksum(tar),
                configDigest=config_digest(tar, src["sourceSha"]))
    (folder / "meta.json").write_bytes(encode(meta))


def artifacts(src):
    rid = src["runId"]
    data = api(f"/actions/runs/{rid}/artifacts?per_page=100")
    require(data["total_count"] == len(data["artifacts"]), "artifact list incomplete")
    return data["artifacts"]


def download(item, folder, expected):
    require(0 < item["size_in_bytes"] <= LIMIT+1048576)
    archive = folder / "archive.zip"
    with archive.open("xb") as out:
        subprocess.run(["gh", "api", f"{API}/actions/artifacts/{item['id']}/zip"],
                       stdout=out, stderr=subprocess.DEVNULL, timeout=600, check=True)
    verify_file(archive, item["digest"][7:])
    with ZipFile(archive) as z:
        require(sorted(z.namelist()) == sorted(expected), "unexpected archive files")
        for entry in z.infolist():
            require(0 < entry.file_size <= expected[entry.filename])
            with z.open(entry) as src, (folder / entry.filename).open("xb") as dst:
                shutil.copyfileobj(src, dst)
    archive.unlink()


def load_pair(src, available, expected=None):
    images = {}
    for service in SERVICES:
        item = select(available, name(service, src))
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            download(item, root, {"image.tar": LIMIT, "meta.json": 4096})
            meta = json.loads((root / "meta.json").read_bytes())
            meta.update(artifactId=item["id"], archiveDigest=item["digest"])
            require("imageId" not in meta and "configDigest" in meta, "CD_ARCHIVE")
            validate_image(meta | {"imageId": meta["buildImageId"]}, service, src)
            if expected is not None:
                require(meta == {k:v for k,v in expected[service].items() if k != "imageId"},
                        "unverified archive")
            tar = root/"image.tar"
            verify_file(tar, meta["sha256"])
            require(config_digest(tar, src["sourceSha"]) == meta["configDigest"], "CD_IMAGE")
            docker("load", "--input", str(tar))
            meta["imageId"] = loaded_identity(local(service, src), src["sourceSha"], meta["configDigest"])
            images[service] = meta
    return images


def tested(src):
    available = artifacts(src)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        download(select(available, name("verified", src)), root, {"verified.json": 65536})
        ev = json.loads((root / "verified.json").read_bytes())
    # Integration predates CI gate. Only the attempt API supplies the seven results.
    validate_evidence(ev, src["sourceSha"], complete=False)
    require(all(ev[k] == v for k, v in src.items() if k != "checks"))
    ev["checks"] = src["checks"]
    validate_evidence(ev, src["sourceSha"])
    for service in SERVICES:
        item = select(available, name(service, src))
        image = ev["images"][service]
        require("configDigest" in image, "CD_ARCHIVE")
        require(item["id"] == image["artifactId"] and item["digest"] == image["archiveDigest"])
    return ev


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("service", choices=SERVICES)
    args = parser.parse_args()
    src = source()
    tag = local(args.service, src)
    docker_args = ["docker", "build", "--platform", PLATFORM, "--provenance=false", "--label",
                   "org.opencontainers.image.revision=" + src["sourceSha"], "--tag", tag,
                   "." if args.service == "backend" else "./yu-ai-code-mother-frontend"]
    subprocess.run(docker_args, check=True)
    save(Path("target/export"), args.service, src)

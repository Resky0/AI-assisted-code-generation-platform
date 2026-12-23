"""Publish an exact, complete draft once. The catalog has no delete operation."""
import argparse
import json
import hashlib
import subprocess
from datetime import datetime
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from artifacts import API, api, gh, download, source, artifacts, name as artifact_name
from cd.evidence import REPO, RID, revision, select
from cd.records import require
from cd.release import (PUBLISH_WORKFLOW, config_bundle, encode, manifest, tag, validate_release)
from publish_pair import check_images
from delivery_errors import fail, stage
from resolve_main_ci import authorize_write, check_policy, final_check, main_sha, recheck


PROOF = "provenance.json"
FILES = {"config.json": 65536, "release.json": 65536, PROOF: 262144}


def verify_proof(record, proof, sha):
    # Verify the exact bytes before accepting claims inside the manifest.
    with stage("CD_PROOF"), TemporaryDirectory() as tmp:
        path, bundle = Path(tmp)/"release.json", Path(tmp)/PROOF
        path.write_bytes(record)
        bundle.write_bytes(proof)
        repo = api("")
        require(repo["id"] == RID and repo["full_name"] == REPO and json.loads(record)["repositoryId"] == RID)
        results = json.loads(gh("attestation", "verify", str(path), "--bundle", str(bundle), "--repo", REPO,
           "--signer-workflow", REPO+"/"+PUBLISH_WORKFLOW, "--source-ref", "refs/heads/main",
           "--source-digest", revision(sha), "--deny-self-hosted-runners", "--format", "json", timeout=90))
        require(len(results) == 1)
        verified = results[0]["verificationResult"]
        cert = verified["signature"]["certificate"]
        require(cert["sourceRepositoryIdentifier"] == str(RID))
        times = [t["timestamp"] for t in verified["verifiedTimestamps"]]
        require(times and all(datetime.fromisoformat(t).tzinfo for t in times))
        return min(times, key=datetime.fromisoformat)


def publication():
    wf = api("/actions/workflows/publish.yml")
    require(wf["path"] == PUBLISH_WORKFLOW and wf["state"] == "active", "CD_SOURCE")
    return dict(workflow=PUBLISH_WORKFLOW, workflowId=wf["id"], runId=int(os.environ["GITHUB_RUN_ID"]),
                attempt=int(os.environ["GITHUB_RUN_ATTEMPT"]), event=os.environ["GITHUB_EVENT_NAME"],
                ref=os.environ["GITHUB_REF"])


def same_release(new, old):
    # A fresh authorization may finish a previously signed draft of the exact same pair.
    ignore = {"publishedAt", "preparedAt", "publication"}
    return ({k: v for k, v in new.items() if k not in ignore} ==
            {k: v for k, v in old.items() if k not in ignore})


def register(catalog, row, bundle):
    sha = row["sourceSha"]
    validate_release(row, bundle, sha)
    existing = catalog.get(sha)
    if existing is None:
        try:
            catalog.create(row, bundle)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            # A lost response may follow a successful publish. Never issue a blind second PATCH.
            existing = catalog.get(sha)
            if existing is None:
                raise
        else:
            existing = catalog.get(sha)
    require(existing is not None, "registration not visible")
    stored, config = existing
    validate_release(stored, config, sha)
    require(same_release(row, stored) and config == bundle,
            "refusing to replace release")
    return stored


class Catalog:
    def __init__(self, proof=None, policy_token=None):
        self.proof = proof
        self.policy_token = policy_token
        self.published_at = None
        self.attested_at = None

    def find(self, sha):
        pages = json.loads(gh("api", "--paginate", "--slurp", API + "/releases?per_page=100"))
        found = [item for page in pages for item in page if item["tag_name"] == tag(sha)]
        require(len(found) <= 1)
        return found[0] if found else None

    def assets(self, release):
        assets = release["assets"]
        names = [a["name"] for a in assets]
        require(len(set(names)) == len(names) and set(names) <= FILES.keys(), "CD_DRAFT")
        files = {}
        for asset in assets:
            require(asset["state"] == "uploaded" and 0 < asset["size"] <= FILES[asset["name"]])
            files[asset["name"]] = gh("api", API + "/releases/assets/" + str(int(asset["id"])),
                                      "-H", "Accept: application/octet-stream")
            require(len(files[asset["name"]]) == asset["size"], "incomplete release asset")
        return files

    def files(self, release):
        files = self.assets(release)
        require("release.json" in files and "config.json" in files, "CD_PROOF")
        row = json.loads(files["release.json"])
        require(encode(row) == files["release.json"])
        if row["schemaVersion"] in (2, 3):
            require(PROOF in files, "CD_PROOF")
            self.attested_at = verify_proof(files["release.json"], files[PROOF], row["sourceSha"])
        else:
            require(row["schemaVersion"] == 1 and PROOF not in files, "CD_PROOF")
            self.attested_at = None
            repo = api("")
            require(repo["id"] == RID and repo["full_name"] == REPO, "CD_SOURCE")
        return row, files["config.json"]

    def get(self, sha, *, inspect_only=False):
        item = self.find(sha)
        if not item or item["draft"]:
            return None
        require(item["immutable"] is True and not item["prerelease"])
        target = api("/git/ref/tags/" + tag(sha))["object"]
        if target["type"] == "tag":
            target = api("/git/tags/" + revision(target["sha"]))["object"]
        require(target["type"] == "commit" and target["sha"] == sha, "unexpected release tag")
        row, config = self.files(item)
        validate_release(row, config, sha)
        require(inspect_only or row["schemaVersion"] in (2, 3), "CD_PROOF")
        self.published_at = item["published_at"]
        require(datetime.fromisoformat(self.published_at).tzinfo, "CD_RECORD")
        return row, config

    def recover_proof(self, record):
        # Look up a missing attachment only by the existing manifest's exact digest.
        with stage("CD_DRAFT"):
            result = api("/attestations/sha256:" + hashlib.sha256(record).hexdigest())
            candidates = result["attestations"]
            require(len(candidates) == 1)
            return encode(candidates[0]["bundle"])

    def repair(self, draft, row, bundle):
        """Never edit a published record, overwrite an asset or combine unrelated attempts."""
        require(draft["author"]["login"] == "github-actions[bot]" and
                draft["tag_name"] == row["tag"] and draft["draft"] is True and
                draft["target_commitish"] == row["sourceSha"] and draft["prerelease"] is False, "CD_DRAFT")
        existing = self.assets(draft)
        require(existing.get("config.json", bundle) == bundle, "CD_DRAFT")
        record = existing.get("release.json", encode(row))
        saved = json.loads(record)
        require(encode(saved) == record and same_release(row, saved), "CD_DRAFT")
        validate_release(saved, bundle, row["sourceSha"])
        proof = existing.get(PROOF)
        if proof is None:
            proof = self.proof if record == encode(row) else self.recover_proof(record)
        require(proof and len(proof) <= FILES[PROOF], "CD_DRAFT")
        verify_proof(record, proof, row["sourceSha"])
        required = {"release.json":record, "config.json":bundle, PROOF:proof}
        with TemporaryDirectory() as tmp:
            for key in required:
                if key in existing:
                    continue
                path = Path(tmp)/key
                path.write_bytes(required[key])
                current = self.find(row["sourceSha"])
                require(current and current["id"] == draft["id"] and current["draft"] is True
                        and current["target_commitish"] == row["sourceSha"] and not current["prerelease"]
                        and current["author"]["login"] == draft["author"]["login"]
                        and self.assets(current) == existing, "CD_DRAFT")
                require(not api("/git/matching-refs/tags/" + row["tag"]), "CD_DRAFT")
                final_check(row["evidence"])
                gh("release", "upload", row["tag"], str(path), "--repo", REPO)
                existing[key] = required[key]
        latest = self.find(row["sourceSha"])
        require(latest and latest["id"] == draft["id"] and latest["tag_name"] == row["tag"]
                and self.assets(latest) == required, "CD_DRAFT")
        return latest

    def create(self, row, bundle):
        sha = row["sourceSha"]
        require(authorize_write() == sha and row["schemaVersion"] == 3, "CD_STALE")
        name = tag(sha)
        draft = self.find(sha)
        if draft is None:
            require(not api("/git/matching-refs/tags/" + name), "CD_DRAFT")
            with TemporaryDirectory() as work:
                config, record = Path(work) / "config.json", Path(work) / "release.json"
                config.write_bytes(bundle)
                record.write_bytes(encode(row))
                proof = Path(work)/PROOF
                proof.write_bytes(self.proof)
                final_check(row["evidence"])
                gh("release", "create", name, str(config), str(record), str(proof), "--repo", REPO,
                   "--target", sha, "--draft", "--title", name, "--notes", "Verified image pair " + sha)
            draft = self.find(sha)
        require(draft and draft["draft"] is True and draft["tag_name"] == name
                and draft["target_commitish"] == sha and draft["prerelease"] is False, "CD_DRAFT")
        if {a["name"] for a in draft["assets"]} != FILES.keys():
            with stage("CD_DRAFT"):
                draft = self.repair(draft, row, bundle)
            require(draft["draft"] and not draft["prerelease"] and draft["target_commitish"] == sha)
        saved, config = self.files(draft)
        require(config == bundle and same_release(row, saved))
        validate_release(saved, config, sha)
        require(not api("/git/matching-refs/tags/" + name), "tag already exists")
        with stage("CD_POLICY"):
            check_policy(self.policy_token)
        _, ev = recheck()
        require(ev == row["evidence"] and main_sha() == sha)
        # Re-read the draft after the slower CI checks and refuse any intervening change.
        latest = self.find(sha)
        fields = ("id", "tag_name", "target_commitish", "draft", "prerelease")
        require(latest and all(latest[k] == draft[k] for k in fields), "CD_RECORD")
        require(self.files(latest) == (saved, config), "CD_RECORD")
        require(not api("/git/matching-refs/tags/" + name), "tag already exists")
        final_check(row["evidence"])
        api("/releases/" + str(int(draft["id"])), "--method", "PATCH", "-F", "draft=false",
            "-f", "make_latest=false")


def prepare(row, bundle):
    root = Path(os.environ["RUNNER_TEMP"])/"verified-release"
    root.mkdir(mode=0o700)
    (root/"release.json").write_bytes(encode(row))
    (root/"config.json").write_bytes(bundle)


def signed_input(expected, config):
    src = source()
    with TemporaryDirectory() as tmp, stage("CD_PROOF"):
        root = Path(tmp)
        download(select(artifacts(src), artifact_name("proof", src)), root, FILES)
        raw = (root/"release.json").read_bytes()
        proof = (root/PROOF).read_bytes()
        require((root/"config.json").read_bytes() == config)
        verify_proof(raw, proof, src["sourceSha"])
        row = json.loads(raw)
        require(raw == encode(expected | {"preparedAt": row["preparedAt"]}))
        validate_release(row, config, src["sourceSha"])
        return row, proof


def main():
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--lookup", metavar="SHA")
    modes.add_argument("--inspect", metavar="SHA")
    modes.add_argument("--prepare", action="store_true")
    modes.add_argument("--register", action="store_true")
    args = parser.parse_args()
    if args.lookup or args.inspect:
        sha = revision(args.lookup or args.inspect)
        catalog = Catalog()
        item = catalog.get(sha, inspect_only=bool(args.inspect))
        require(item, "CD_RECORD")
        status = check_images(*item) if args.lookup else "REGISTERED"
        print(encode(dict(status=status, publishedAt=catalog.published_at, attestedAt=catalog.attested_at,
                          deployable=False, release=item[0])).decode())
        return
    token = os.environ.pop("CD_POLICY_READ_TOKEN", None)
    authorize_write()
    if args.register:
        with stage("CD_POLICY"):
            check_policy(token)
    src, ev = recheck()
    bundle = config_bundle()
    row = manifest(ev, json.loads(os.environ["PAIR"]), bundle, publication=publication())
    require(row["schemaVersion"] == 3, "CD_SCHEMA")
    if args.prepare:
        check_images(row, bundle)
        final_check(ev)
        prepare(row, bundle)
        return
    row, proof = signed_input(row, bundle)
    check_images(row, bundle)
    catalog = Catalog(proof, token)
    registered = register(catalog, row, bundle)
    try:
        final_check(registered["evidence"])
    except Exception:
        raise ValueError("CD_POSTCHECK") from None
    print("Verified immutable release", registered["releaseId"], catalog.published_at)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        fail(error, "CD_RECORD")

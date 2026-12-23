"""Offline tests for release races, archived rules and identity boundaries."""
import io
import json
import subprocess
import tarfile
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import artifacts
import register_release as reg
import resolve_main_ci as gate
import publish_pair as push
from cd import evidence, release
from cd_lab.t01 import Registry, sample


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.sha = "a"*40
        self.ev = sample(self.sha, modern=True)
        self.registry = Registry()
        self.pair = push.push_pair(self.ev, self.registry)
        self.bundle = release.config_bundle()
        self.pub = dict(workflow=release.PUBLISH_WORKFLOW, workflowId=90, runId=31,
                        attempt=1, ref="refs/heads/main", event="push")
        self.row = release.manifest(self.ev, self.pair, self.bundle, publication=self.pub)

    def test_no_implicit_branch_or_bypass(self):
        policy = dict(custom_branch_policies=True, protected_branches=False)
        for rule, bypass in [({"name":"main"}, False), ({"name":"main","type":"branch"}, True)]:
            with patch.object(gate, "api", side_effect=[
                    dict(deployment_branch_policy=policy, can_admins_bypass=bypass),
                    dict(total_count=1, branch_policies=[rule])]), self.assertRaises(ValueError):
                gate.check_environment()

    def test_archived_rules(self):
        legacy = sample(self.sha)
        pair = push.push_pair(legacy, Registry())
        rows = [release.manifest(legacy, pair, self.bundle, publication=p) for p in (None, self.pub)]
        with patch.multiple(evidence, CHECKS=("new",), SMOKE=("new",), SERVICES=("other",),
                            PLATFORM="linux/arm64"), patch.object(release, "PACKAGES", {}):
            for row in [*rows, self.row]:
                release.validate_release(row, self.bundle, self.sha)

    def test_rerun_during_readback(self):
        draft = dict(id=1, tag_name=self.row["tag"], draft=True, prerelease=False, target_commitish=self.sha,
                     assets=[{"name": n} for n in reg.FILES])
        cat = reg.Catalog()
        with patch.object(cat,"find",return_value=draft), patch.object(
                cat,"files",return_value=(self.row,self.bundle)), patch.object(
                reg,"authorize_write",return_value=self.sha), patch.object(reg,"main_sha",return_value=self.sha), patch.object(
                reg,"check_policy"), patch.object(reg,"recheck",return_value=({},self.ev)), patch.object(
                gate,"lookup",return_value=None) as lookup, patch.object(gate,"authorize_write",return_value=self.sha), patch.object(
                reg,"api",return_value=[]) as api:
            with self.assertRaisesRegex(ValueError, "CD_STALE"):
                cat.create(self.row,self.bundle)
            lookup.assert_called_once()
            self.assertFalse(any("PATCH" in call.args for call in api.call_args_list))

    def test_docker_save_config_identity(self):
        config = json.dumps({"os":"linux","architecture":"amd64","config":{"Labels":{
            "org.opencontainers.image.revision":self.sha}}}).encode()
        digest = sha256(config).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"image.tar"
            for key in (digest+".json", "blobs/sha256/"+digest):
                with tarfile.open(path,"w") as tar:
                    for name, data in [(key,config),("manifest.json",json.dumps([{"Config":key}]).encode())]:
                        entry = tarfile.TarInfo(name)
                        entry.size = len(data)
                        tar.addfile(entry,io.BytesIO(data))
                self.assertEqual(artifacts.config_digest(path,self.sha),"sha256:"+digest)
                with self.assertRaises(ValueError):
                    artifacts.config_digest(path,"f"*40)

    def test_repository_name_reuse(self):
        with patch.object(reg,"api",return_value=dict(id=1,full_name=evidence.REPO)), patch.object(
                reg,"gh",return_value=b"[]"), self.assertRaisesRegex(ValueError,"CD_PROOF"):
            reg.verify_proof(release.encode(self.row), b"proof", self.sha)

    def test_rerun_after_job_list(self):
        run = dict(run_attempt=2, status="completed", conclusion="success", head_sha=self.sha)
        with patch.object(gate, "authorize_write", return_value=self.sha), patch.object(
                gate, "lookup", return_value=self.ev), patch.object(gate, "api", return_value=run), \
                self.assertRaisesRegex(ValueError, "CD_STALE"):
            gate.final_check(self.ev)

    def test_before_push_and_remote_config(self):
        image = self.ev["images"]["backend"]
        loaded = image | {"imageId": image["configDigest"]}
        def stale():
            raise ValueError("CD_STALE")
        remote = push.Registry(self.ev, {"backend": loaded}, stale)
        with patch.object(push, "inspect", return_value=loaded["imageId"]), patch.object(push, "docker") as docker:
            with self.assertRaisesRegex(ValueError, "CD_STALE"):
                remote.push("backend", image)
            self.assertEqual([c.args[0] for c in docker.call_args_list], ["tag"])
        self.assertEqual(release.delivery_status(self.row, self.bundle, self.sha, self.registry.pull), "VERIFIED")
        self.registry.store["backend", self.pair["backend"]] = image["imageId"]
        self.assertEqual(release.delivery_status(self.row, self.bundle, self.sha, self.registry.pull), "BLOCKED")

    def test_certificate_identity_required(self):
        for certificate in [{}, {"sourceRepositoryIdentifier": "1"}]:
            result = dict(signature=dict(certificate=certificate),
                          verifiedTimestamps=[{"timestamp": "2026-12-22T01:02:03Z"}])
            with patch.object(reg, "api", return_value=dict(id=evidence.RID, full_name=evidence.REPO)), \
                    patch.object(reg, "gh", return_value=release.encode([dict(verificationResult=result)])), \
                    self.assertRaisesRegex(ValueError, "CD_PROOF"):
                reg.verify_proof(release.encode(self.row), b"proof", self.sha)


class CatalogTests(unittest.TestCase):
    """Replace GitHub transport only. Exercise the actual draft, assets and immutable readback."""
    def setUp(self):
        self.sha = "a"*40
        self.ev = sample(self.sha, modern=True)
        self.bundle = release.config_bundle()
        pub = dict(workflow=release.PUBLISH_WORKFLOW, workflowId=90, runId=31,
                   attempt=1, ref="refs/heads/main", event="push")
        self.row = release.manifest(self.ev, push.push_pair(self.ev, Registry()), self.bundle, publication=pub)
        self.release = None
        self.files = {}
        self.writes = []
        self.lose_reply = False
        self.catalog = reg.Catalog(self.proof(release.encode(self.row)))
        for name, options in {
            "gh": dict(side_effect=self.gh), "api": dict(side_effect=self.api),
            "authorize_write": dict(return_value=self.sha), "main_sha": dict(return_value=self.sha),
            "recheck": dict(return_value=({}, self.ev)), "check_policy": {}, "final_check": {},
        }.items():
            self.enterContext(patch.object(reg, name, **options))

    @staticmethod
    def proof(record):
        return release.encode({"subject": sha256(record).hexdigest()})

    def start_draft(self):
        self.release = dict(id=123, author={"login": "github-actions[bot]"}, draft=True,
                            prerelease=False, tag_name=self.row["tag"], target_commitish=self.sha, assets=[])

    def attach(self, name, body):
        self.assertNotIn(name, self.files)
        self.assertTrue(self.release["draft"])
        self.files[name] = body
        self.release["assets"].append(dict(name=name, state="uploaded", size=len(body), id=len(self.files)))

    def gh(self, *args, **kwargs):
        if args[:3] == ("api", "--paginate", "--slurp"):
            return release.encode([[self.release] if self.release else []])
        if args[0] == "api" and args[1].startswith(reg.API + "/releases/assets/"):
            return list(self.files.values())[int(args[1].split("/")[-1])-1]
        if args[:2] == ("attestation", "verify"):
            record = Path(args[2]).read_bytes()
            self.assertEqual(Path(args[4]).read_bytes(), self.proof(record))
            cert = dict(sourceRepositoryIdentifier=str(evidence.RID))
            result = dict(signature=dict(certificate=cert),
                          verifiedTimestamps=[{"timestamp": "2026-12-22T01:02:03Z"}])
            return release.encode([dict(verificationResult=result)])
        self.assertEqual(args[0], "release")
        self.assertNotIn("--clobber", args)
        self.assertEqual(args[2], self.row["tag"])
        if args[1] == "create":
            self.assertIn("--draft", args)
            self.assertIsNone(self.release)
            self.start_draft()
        else:
            self.assertEqual(args[1], "upload")
        for path in map(Path, args[3:args.index("--repo")]):
            self.attach(path.name, path.read_bytes())
            self.writes.append(path.name)

    def api(self, path, *args):
        if path == "":
            return dict(id=evidence.RID, full_name=evidence.REPO)
        if path == "/git/matching-refs/tags/" + self.row["tag"]:
            return []
        if path == "/git/ref/tags/" + self.row["tag"]:
            return {"object": dict(type="commit", sha=self.sha)}
        if path.startswith("/attestations/"):
            record = self.files["release.json"]
            self.assertEqual(path, "/attestations/sha256:" + sha256(record).hexdigest())
            return {"attestations": [{"bundle": json.loads(self.proof(record))}]}
        self.assertEqual(path, "/releases/123")
        self.assertIn("PATCH", args)
        self.assertIn("draft=false", args)
        self.assertEqual(self.files.keys(), reg.FILES.keys())
        self.writes.append("PATCH")
        self.release.update(draft=False, immutable=True, published_at="2026-12-22T01:03:00Z")
        if self.lose_reply:
            raise subprocess.TimeoutExpired("gh", 20)

    def register(self):
        return reg.register(self.catalog, self.row, self.bundle)

    def test_lost_publish_response_and_retry(self):
        self.lose_reply = True
        self.assertEqual(self.register(), self.row)
        self.assertEqual(self.register(), self.row)
        self.assertEqual(self.writes.count("PATCH"), 1)
        self.assertEqual(self.catalog.attested_at, "2026-12-22T01:02:03Z")
        self.assertEqual(self.catalog.published_at, "2026-12-22T01:03:00Z")
        self.assertNotIn("publishedAt", self.row)

    def test_recover_prior_signed_record(self):
        self.start_draft()
        old = self.row | {"publication": self.row["publication"] | {"runId": 30}}
        self.attach("release.json", release.encode(old))
        self.assertEqual(self.register(), old)
        self.assertEqual(self.writes, ["config.json", reg.PROOF, "PATCH"])

    def test_recover_config_only(self):
        self.start_draft()
        self.attach("config.json", self.bundle)
        self.assertEqual(self.register(), self.row)
        self.assertEqual(self.writes, ["release.json", reg.PROOF, "PATCH"])

    def test_draft_conflicts_never_write(self):
        self.start_draft()
        self.release["author"]["login"] = "other"
        with self.assertRaisesRegex(ValueError, "CD_DRAFT"):
            self.register()
        self.start_draft()
        self.attach("config.json", b"unknown")
        with self.assertRaisesRegex(ValueError, "CD_DRAFT"):
            self.register()
        self.assertEqual(self.writes, [])


if __name__ == "__main__":
    unittest.main()

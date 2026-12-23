import json
import os
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from _cd import ROOT
from cd_lab.fixtures import Lab, Clock
from cd_lab.t01 import sample, run, Registry, attempt
from cd.evidence import validate_evidence, validate_run, select, CHECKS, REPO, RID
from cd.release import manifest, validate_release, config_bundle, encode
from resolve_main_ci import wait_ci, lookup, recheck, check_policy, resolve
from register_release import Catalog
from publish_pair import push_pair, Registry as RemoteRegistry
from artifacts import tested, download


class Contracts(unittest.TestCase):
    def setUp(self):
        self.sha = "a" * 40
        self.run, self.jobs = attempt(self.sha)
        env = patch.dict(os.environ, GITHUB_REPOSITORY=REPO, GITHUB_REPOSITORY_ID=str(RID),
                         GITHUB_REF="refs/heads/main", GITHUB_EVENT_NAME="workflow_dispatch",
                         GITHUB_SHA=self.sha, TESTED_RUN="7", TESTED_ATTEMPT="1",
                         GITHUB_RUN_ID="31", GITHUB_RUN_ATTEMPT="1", APPROVED_RUN="31",
                         APPROVED_ATTEMPT="1", APPROVED_SHA=self.sha, CD_PUBLISH_ENABLED="true",
                         GITHUB_WORKFLOW_REF=REPO+"/.github/workflows/publish.yml@refs/heads/main")
        self.publication = dict(workflow=".github/workflows/publish.yml", workflowId=90, runId=31,
                                attempt=1, ref="refs/heads/main", event="workflow_dispatch")
        env.start()
        self.addCleanup(env.stop)

    @patch("resolve_main_ci.api")
    def test_lookup(self, api):
        head = {"object": {"sha": self.sha}}
        wf = dict(id=8, path=self.run["path"], state="active")
        runs = dict(total_count=1, workflow_runs=[self.run])
        api.side_effect = [head, wf, runs, dict(total_count=7, jobs=self.jobs)]
        self.assertEqual(lookup()["checks"], dict.fromkeys(CHECKS, "success"))
        self.assertIn("/attempts/1/jobs", api.call_args.args[0])
        for invalid in ([{"object": {"sha": "b"*40}}],
                        [head, wf, runs | {"total_count": 2}],
                        [head, wf, runs | {"workflow_runs": [self.run | {"conclusion": "failure"}]}]):
            api.side_effect = invalid
            with self.assertRaises(ValueError):
                lookup()
        api.side_effect = [head, wf, {"total_count": 0}]
        self.assertIsNone(lookup())
        with patch("resolve_main_ci.lookup", return_value={"runId": 7, "attempt": 2}):
            with self.assertRaises(ValueError):
                recheck()

    @patch("resolve_main_ci.subprocess.check_output")
    @patch("resolve_main_ci.check_environment")
    def test_policy(self, environment, probe):
        with patch.dict(os.environ, CD_POLICY_READ_TOKEN=""):
            with self.assertRaises(ValueError):
                check_policy()
            probe.assert_not_called()
        with patch.dict(os.environ, CD_POLICY_READ_TOKEN="mock"):
            probe.return_value = b'{"enabled":false}'
            with self.assertRaises(ValueError):
                check_policy()
            os.environ["CD_POLICY_READ_TOKEN"] = "mock"
            probe.return_value = b'{"enabled":true}'
            check_policy()
            environment.assert_called()
            self.assertNotIn("CD_POLICY_READ_TOKEN", probe.call_args.kwargs["env"])
            self.assertEqual(probe.call_args.kwargs["timeout"], 15)

    @patch("resolve_main_ci.check_policy")
    @patch("resolve_main_ci.lookup")
    @patch("register_release.Catalog.get")
    @patch("resolve_main_ci.output")
    @patch("publish_pair.check_images")
    def test_existing(self, check, output, get, lookup_mock, policy):
        source = validate_run(self.run, self.jobs, self.sha, 8)
        lookup_mock.return_value = source
        get.return_value = ({"evidence": source}, b"")
        resolve()
        check.assert_called_once_with(*get.return_value)
        output.assert_called_once_with(publish="false")
        lookup_mock.return_value = source | {"attempt": 2}
        with self.assertRaises(ValueError):
            resolve()
        output.assert_called_once()

    @patch("artifacts.artifacts")
    @patch("artifacts.download")
    def test_bind_attempt_to_archives(self, fetch, listing):
        ev = sample(self.sha, modern=True)
        source = validate_run(self.run, self.jobs, self.sha, 8)
        items = [dict(id=i["artifactId"], digest=i["archiveDigest"], expired=False, name=s+"-7-1")
                 for s, i in ev["images"].items()]
        items.append(dict(id=100, digest="sha256:"+"f"*64, expired=False, name="verified-7-1"))
        listing.return_value = items
        partial = {k: v for k, v in ev.items() if k != "checks"}
        fetch.side_effect = lambda item, root, expected: (root/"verified.json").write_bytes(encode(partial))
        self.assertEqual(tested(source), ev)
        items[0]["id"] += 50
        with self.assertRaises(ValueError):
            tested(source)
        partial["checks"] = ev["checks"]
        with self.assertRaises(ValueError):
            tested(source)

    @patch("artifacts.subprocess.run")
    def test_zip_boundary(self, fetch):
        from hashlib import sha256
        from io import BytesIO
        for name, content, valid in [("verified.json", b"{}", True), ("../x", b"x", False),
                                     ("verified.json", b"x"*21, False)]:
            data = BytesIO()
            with ZipFile(data, "w") as archive:
                archive.writestr(name, content)
            raw = data.getvalue()
            fetch.side_effect = lambda *args, **kwargs: kwargs["stdout"].write(raw)
            item = dict(id=10, size_in_bytes=len(raw), digest="sha256:"+sha256(raw).hexdigest())
            with tempfile.TemporaryDirectory() as tmp:
                if valid:
                    download(item, Path(tmp), {"verified.json": 20})
                    self.assertEqual((Path(tmp)/name).read_bytes(), content)
                else:
                    with self.assertRaises(ValueError):
                        download(item, Path(tmp), {"verified.json": 20})

    @patch("register_release.api")
    def test_release_identity(self, api):
        catalog = Catalog()
        item = dict(draft=False, immutable=True, prerelease=False)
        with patch.object(catalog, "find", return_value=item):
            api.return_value = {"object": {"type": "commit", "sha": "b"*40}}
            with self.assertRaises(ValueError):
                catalog.get(self.sha)
            item["immutable"] = False
            with self.assertRaises(ValueError):
                catalog.get(self.sha)
            item["draft"] = True
            self.assertIsNone(catalog.get(self.sha))
        registry = Registry()
        with patch.object(registry, "pull", return_value="wrong"):
            with self.assertRaises(ValueError):
                push_pair(sample(self.sha), registry)

    @patch("publish_pair.inspect")
    @patch("publish_pair.docker")
    def test_containerd_remote_digest(self, docker, inspect):
        ev = sample(self.sha)
        image = ev["images"]["backend"]
        value = image["imageId"]
        inspect.return_value = value
        remote = RemoteRegistry(ev)
        raw = json.dumps({"schemaVersion":2, "config":{"digest":value}})
        docker.side_effect = ["", "pushed", "Digest:  "+value, "pulled", raw]
        self.assertEqual(remote.push("backend", image), value)
        self.assertEqual(remote.pull("backend", value), value)
        self.assertTrue(docker.call_args.args[-1].endswith("@"+value))
        pair = {s: i["imageId"] for s, i in ev["images"].items()}
        manifest(ev, pair, config_bundle())
        for output in ("", "Digest:  sha256:" + "0"*64):
            docker.side_effect = ["", "digest: " + value, output]
            with self.assertRaises(ValueError):
                remote.push("backend", image)

    def test_sources(self):
        for changes in [dict(event="pull_request"), dict(event="workflow_dispatch"),
                        dict(head_branch="dev"), dict(head_sha="b" * 40), dict(repository={"id": 0}),
                        dict(workflow_id=9), dict(conclusion="cancelled"), dict(conclusion="failure")]:
            with self.assertRaises(ValueError):
                validate_run(self.run | changes, self.jobs, self.sha, 8)
        for job in [dict(run_attempt=2), dict(conclusion="skipped"), dict(conclusion="failure"),
                    dict(conclusion="cancelled"), dict(name=CHECKS[1])]:
            with self.assertRaises(ValueError):
                validate_run(self.run, [self.jobs[0] | job, *self.jobs[1:]], self.sha, 8)
        with self.assertRaises(ValueError):
            validate_run(self.run, self.jobs[:-1], self.sha, 8)

    @patch("register_release.final_check")
    @patch("register_release.main_sha")
    @patch("register_release.recheck")
    @patch("register_release.check_policy")
    @patch("register_release.api")
    def test_finalize_only_exact_draft(self, api, policy, recheck_mock, main, final):
        catalog = Catalog()
        main.return_value = self.sha
        ev = sample(self.sha, modern=True)
        config = config_bundle()
        row = manifest(ev, push_pair(ev, Registry()), config, publication=self.publication)
        draft = dict(id=100, draft=True, tag_name=row["tag"], target_commitish=self.sha,
                     prerelease=False, assets=[{"name":n, "download_count":0} for n in ("config.json","release.json","provenance.json")])
        api.return_value = []
        with patch.object(catalog, "find", return_value=draft), patch.object(
                catalog, "files", return_value=(row, config)):
            recheck_mock.return_value = ({}, ev | {"attempt": 2})
            with self.assertRaises(ValueError):
                catalog.create(row, config)
            self.assertFalse(any("PATCH" in call.args for call in api.call_args_list))
            recheck_mock.return_value = ({}, ev)
            with patch.object(catalog, "find", side_effect=[draft, draft | {"assets":[a | {"download_count":1} for a in draft["assets"]]}]):
                catalog.create(row, config)
            self.assertEqual(api.call_args.args[:3], ("/releases/100", "--method", "PATCH"))
            api.reset_mock()
            with patch.object(catalog, "find", side_effect=[draft, draft | {"id":101}]), self.assertRaises(ValueError):
                catalog.create(row, config)
            self.assertFalse(any("PATCH" in call.args for call in api.call_args_list))
            policy.assert_called()
            final.assert_called_once_with(ev)
            api.reset_mock()
            draft["target_commitish"] = "b"*40
            with self.assertRaises(ValueError):
                catalog.create(row, config)
            api.assert_not_called()

    @patch("register_release.verify_proof")
    def test_archive_to_release(self, verify):
        ev = sample(self.sha)
        source = validate_run(self.run, self.jobs, self.sha, 8)
        bundle = config_bundle()
        row = manifest(ev, push_pair(ev, Registry()), bundle, publication=self.publication)
        assets = [dict(id=i, state="uploaded", name=n, size=len(data))
                  for i, (n, data) in enumerate([("release.json", encode(row)), ("config.json", bundle),
                                                ("provenance.json", b"proof")], 1)]
        item = dict(assets=assets, immutable=True, draft=False, prerelease=False,
                    published_at="2026-12-22T00:00:00Z")
        catalog = Catalog()
        with patch.object(catalog, "find", return_value=item), patch(
                "register_release.api", return_value={"object": {"type": "commit", "sha": self.sha}}), patch(
                "register_release.gh", side_effect=[encode(row), bundle, b"proof", encode(row), bundle]):
            stored, saved = catalog.get(self.sha)
            self.assertEqual(stored["ci"]["checks"], source["checks"])
            self.assertEqual(saved, bundle)
            verify.assert_called_once_with(encode(row), b"proof", self.sha)
            assets.pop()
            with self.assertRaises(ValueError):
                catalog.get(self.sha)

    def test_clock(self):
        for ready in (3900, 7200, 7230):
            clock = Clock()
            poll = lambda: self.run if clock.now() >= ready else None
            if ready > 7200:
                with self.assertRaises(TimeoutError):
                    wait_ci(poll, clock.now, clock.sleep)
            else:
                self.assertEqual(wait_ci(poll, clock.now, clock.sleep), self.run)
            self.assertEqual(clock.now(), min(ready, 7200))

    def test_evidence(self):
        ev = sample(self.sha)
        for field, bad in [("repositoryId", 0), ("platform", "linux/arm64"), ("attempt", 2),
                           ("source", "unknown"), ("checks", {}), ("schemaVersion", True)]:
            with self.assertRaises(ValueError):
                validate_evidence(ev | {field: bad}, self.sha)
        for key in ("html", "vue_project", "preview", "publish", "cover", "stream", "tools", "build"):
            invalid = deepcopy(ev)
            del invalid["smoke"][key]
            with self.assertRaises(ValueError):
                validate_evidence(invalid, self.sha)
        a = dict(name="backend-7-1", id=1, expired=False, digest="sha256:"+"1"*64)
        for artifacts in ([], [a, a], [a | {"expired": True}]):
            with self.assertRaises(ValueError):
                select(artifacts, "backend-7-1")

    def test_config(self):
        ev = sample(self.sha)
        digests = {s: "sha256:" + c * 64 for s, c in zip(("backend", "frontend"), "ab")}
        bundle = config_bundle()
        row = manifest(ev, digests, bundle)
        validate_release(row, bundle, self.sha)
        for bad in [dict(sourceSha="f"*40), dict(images={}), dict(compatibility={}), dict(releaseId="latest")]:
            with self.assertRaises(ValueError):
                validate_release(row | bad, bundle, self.sha)
        with self.assertRaises(ValueError):
            validate_release(row, bundle + b"x", self.sha)

    def test_t01(self):
        with tempfile.TemporaryDirectory() as tmp:
            lab = Lab(Path(tmp))
            result = run(lab)
            self.assertEqual(result, {"count": 3, "builds": 6, "blocked": 15})
            lab.clean(lab.volumes)


if __name__ == "__main__":
    unittest.main()

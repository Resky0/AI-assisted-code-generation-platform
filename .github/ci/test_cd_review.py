"""Regression tests for the MVP review. No GitHub, engine or registry access."""
import os
import json
import io
from contextlib import redirect_stdout
import subprocess
import unittest
from unittest.mock import patch

import compose_check as stack
import resolve_main_ci as gate
import register_release as register
import publish_pair
from delivery_errors import fail
from cd import release
from cd.evidence import REPO, RID
from cd_lab.t01 import Registry, sample


class Review(unittest.TestCase):
    def setUp(self):
        self.sha = "a"*40
        self.ev = sample(self.sha)
        self.registry = Registry()
        self.pair = publish_pair.push_pair(self.ev, self.registry)
        self.bundle = release.config_bundle()
        self.row = release.manifest(self.ev, self.pair, self.bundle)
        self.publication = dict(workflow=release.PUBLISH_WORKFLOW, workflowId=90,
                                runId=31, attempt=2, ref="refs/heads/main", event="push")
        self.signed_row = release.manifest(self.ev, self.pair, self.bundle, publication=self.publication)
        env = patch.dict(os.environ, GITHUB_REPOSITORY=REPO, GITHUB_REPOSITORY_ID=str(RID),
                         GITHUB_REF="refs/heads/main", GITHUB_EVENT_NAME="push", GITHUB_SHA=self.sha,
                         GITHUB_RUN_ID="31", GITHUB_RUN_ATTEMPT="2", CD_PUBLISH_ENABLED="true",
                         APPROVED_RUN="31", APPROVED_ATTEMPT="2", APPROVED_SHA=self.sha,
                         GITHUB_WORKFLOW_REF=REPO+"/.github/workflows/publish.yml@refs/heads/main")
        env.start()
        self.addCleanup(env.stop)

    def test_write_guard(self):
        gate.authorize_write()
        for field, value in (("CD_PUBLISH_ENABLED", "false"), ("APPROVED_RUN", "32"),
                             ("APPROVED_ATTEMPT", "1"), ("APPROVED_SHA", "b"*40),
                             ("GITHUB_REF", "refs/heads/dev"), ("GITHUB_REPOSITORY_ID", "1"),
                             ("GITHUB_WORKFLOW_REF", "other")):
            with self.subTest(field=field), patch.dict(os.environ, {field: value}), self.assertRaises(ValueError):
                gate.authorize_write()

    def test_late_response(self):
        elapsed = [0]
        def poll():
            elapsed[0] += 5
            return "success" if elapsed[0] > 7200 else None
        with self.assertRaises(TimeoutError):
            gate.wait_ci(poll, lambda: elapsed[0], lambda n: elapsed.__setitem__(0, elapsed[0]+n))

    def test_historical_config(self):
        with patch.object(release, "COMPAT", {"layout": 2}), patch.object(
                release, "config_bundle", return_value=b"changed"):
            release.validate_release(self.row, self.bundle, self.sha)
            release.validate_release(self.signed_row, self.bundle, self.sha)
        with self.assertRaises(ValueError):
            release.validate_release(self.row, self.bundle+b" ", self.sha)
        with self.assertRaises(ValueError):
            release.validate_release(self.row | {"schemaVersion": 99}, self.bundle, self.sha)

    def test_no_implicit_deployment(self):
        status = release.delivery_status
        self.assertEqual(status(self.row, self.bundle, self.sha), "REGISTERED")
        self.assertEqual(status(self.row, self.bundle, self.sha, self.registry.pull), "BLOCKED")
        args = (self.signed_row, self.bundle, self.sha, self.registry.pull)
        self.assertEqual(status(*args), "VERIFIED")
        target = dict(self.signed_row["compatibility"], executor="1.1")
        self.assertEqual(status(*args, target), "BLOCKED")
        from copy import deepcopy
        future = deepcopy(self.signed_row)
        future["compatibility"]["maintenanceProtocol"] = "v1"
        target["maintenanceProtocol"] = "v1"
        args = (future, self.bundle, self.sha, self.registry.pull)
        self.assertEqual(status(*args, target), "DEPLOYABLE")
        for bad in ({"layout":2}, {"migrations":[]}, {"executor":"0.9"}, {"maintenanceProtocol":"v2"}):
            self.assertEqual(status(*args, target | bad), "BLOCKED")

    @patch("resolve_main_ci.api")
    def test_policy_environment(self, api):
        env = {"deployment_branch_policy":{"custom_branch_policies":True, "protected_branches":False}}
        for name, kind in (("main","branch"), ("main","tag"), ("dev","branch"), ("*","branch")):
            api.side_effect = [env, {"total_count":1, "branch_policies":[dict(name=name,type=kind)]}]
            if name == "main" and kind == "branch":
                gate.check_environment()
            else:
                with self.assertRaises(ValueError):
                    gate.check_environment()
        api.side_effect = [{"deployment_branch_policy":None}]
        with self.assertRaises(ValueError):
            gate.check_environment()

    def test_custom_docker_settings(self):
        for key in ("DOCKER_CONFIG", "DOCKER_CONTEXT", "DOCKER_HOST", "BUILDX_BUILDER"):
            with patch.dict(os.environ, {key:"custom"}), patch.object(stack,"docker") as docker:
                with self.assertRaises(ValueError):
                    stack.local_engine()
                docker.assert_not_called()

    def test_engine_change_before_up(self):
        obj = stack.Stack.__new__(stack.Stack)
        obj.engine, obj.env, obj.base = "one", {}, ["docker", "compose"]
        with patch.object(stack, "local_engine", return_value="two"), patch.object(
                stack.subprocess, "run") as run, self.assertRaises(ValueError):
            obj.call("up")
        run.assert_not_called()

    def test_existing_missing_image(self):
        self.registry.store.clear()
        with patch.object(gate, "lookup", return_value={"sourceSha": self.sha}), patch.object(
                gate, "check_policy"), patch.object(register.Catalog, "get", return_value=(self.signed_row, self.bundle)), patch.object(
                publish_pair, "Registry", return_value=self.registry), patch.object(gate, "output") as output:
            with self.assertRaisesRegex(ValueError, "CD_IMAGE"):
                gate.resolve()
            output.assert_not_called()

    @patch("register_release.api", return_value={"id":RID, "full_name":REPO})
    def test_proof_uses_trusted_workflow(self, repo):
        with patch.object(register, "gh") as gh:
            gh.return_value = json.dumps([{"verificationResult":{
                "signature":{"certificate":{"sourceRepositoryIdentifier":str(RID)}},
                "verifiedTimestamps":[{"timestamp":"2026-12-22T01:00:00Z"}]}}])
            register.verify_proof(release.encode(self.signed_row), b"bundle", self.sha)
            args = gh.call_args.args
            self.assertIn("--deny-self-hosted-runners", args)
            for flag, value in (("--repo", REPO), ("--source-digest", self.sha),
                                ("--signer-workflow", REPO+"/.github/workflows/publish.yml"),
                                ("--source-ref", "refs/heads/main")):
                self.assertEqual(args[args.index(flag)+1], value)
            gh.side_effect = subprocess.CalledProcessError(1, ["P0_SYNTHETIC_PRIVATE"])
            with self.assertRaisesRegex(ValueError,"CD_PROOF"):
                register.verify_proof(release.encode(self.signed_row), b"bad", self.sha)

    def test_unsigned_record_is_not_trusted(self):
        catalog = register.Catalog()
        with patch.object(catalog, "find", return_value=dict(immutable=True, draft=False, prerelease=False)), patch.object(
                register, "api", return_value={"object":{"type":"commit","sha":self.sha}}), patch.object(
                catalog, "files", return_value=(self.row, self.bundle)), self.assertRaises(ValueError):
            catalog.get(self.sha)

    def test_signed_input_bound_to_approved_attempt(self):
        ev = sample(self.sha, modern=True)
        row = release.manifest(ev, self.pair, self.bundle, publication=self.publication)
        def download(item, root, expected):
            (root/"release.json").write_bytes(release.encode(row))
            (root/"config.json").write_bytes(self.bundle)
            (root/"provenance.json").write_bytes(b"proof")
        artifact = dict(name="proof-31-2", id=123, expired=False, digest="sha256:"+"a"*64)
        with patch.object(register, "artifacts", return_value=[artifact]), patch.object(
                register, "download", side_effect=download), patch.object(register, "verify_proof") as verify:
            self.assertEqual(register.signed_input(row, self.bundle), (row, b"proof"))
            verify.assert_called_once_with(release.encode(row), b"proof", self.sha)
            previous = row | {"publication":self.publication | {"attempt":1}}
            with self.assertRaisesRegex(ValueError, "CD_PROOF"):
                register.signed_input(previous, self.bundle)
            artifact["expired"] = True
            with self.assertRaisesRegex(ValueError, "CD_PROOF"):
                register.signed_input(row, self.bundle)

    def test_diagnostics_are_redacted(self):
        marker = "P0_SYNTHETIC_PRIVATE"
        out = io.StringIO()
        with patch.dict(os.environ, GITHUB_STEP_SUMMARY=""), redirect_stdout(out), self.assertRaises(SystemExit):
            fail(subprocess.CalledProcessError(1, [marker], stderr=marker), "CD_ARCHIVE")
        self.assertNotIn(marker, out.getvalue())
        self.assertIn("BLOCKED [CD_ARCHIVE]", out.getvalue())


if __name__ == "__main__":
    unittest.main()

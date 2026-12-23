"""Independent workflow invariants. CI uses yq v4, local checks also support PyYAML."""
import json
import shutil
import subprocess
import unittest

from _cd import ROOT
from cd.evidence import CHECKS, REPO, RID


def workflow(name):
    file = ROOT/".github"/"workflows"/(name+".yml")
    if shutil.which("yq"):
        return json.loads(subprocess.check_output(["yq", "eval", "-o=json", ".", str(file)]))
    import yaml
    return yaml.load(file.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


class WorkflowPolicy(unittest.TestCase):
    def setUp(self):
        self.ci = workflow("ci")
        self.publish = workflow("publish")

    def test_write_scopes(self):
        self.assertEqual(self.publish["permissions"], {})
        expected = {
            "resolve": dict(actions="read", contents="read", packages="read", attestations="read"),
            "push": dict(actions="read", contents="read", packages="write"),
            "attest": {"actions":"read", "contents":"read", "packages":"read",
                       "id-token":"write", "attestations":"write"},
            "register": dict(actions="read", contents="write", packages="read", attestations="read"),
        }
        self.assertEqual({k: j["permissions"] for k,j in self.publish["jobs"].items()}, expected)
        self.assertEqual(self.ci["permissions"], {"contents":"read"})
        for job in self.ci["jobs"].values():
            self.assertNotIn("environment", job)
            self.assertTrue(set(job.get("permissions", {}).values()) <= {"read"})
            self.assertNotIn("secrets.", json.dumps(job))

    def test_authorization(self):
        pub = self.publish
        self.assertEqual(set(pub["on"]), {"push","workflow_dispatch"})
        self.assertEqual(pub["on"]["push"], {"branches":["main"]})
        self.assertEqual(str(pub["concurrency"]["cancel-in-progress"]).lower(), "false")
        self.assertIn("github.sha", pub["concurrency"]["group"])
        jobs = pub["jobs"]
        self.assertEqual(int(jobs["resolve"]["timeout-minutes"]), 125)
        self.assertEqual(jobs["push"]["needs"], "resolve")
        self.assertEqual(jobs["attest"]["needs"], ["resolve","push"])
        self.assertEqual(jobs["register"]["needs"], ["resolve","push","attest"])
        for name, job in jobs.items():
            gate = job["if"]
            self.assertNotIn("||", gate)
            for check in (f"github.repository_id == '{RID}'", f"github.repository == '{REPO}'",
                          "github.ref == 'refs/heads/main'", "vars.CD_PUBLISH_ENABLED == 'true'"):
                self.assertIn(check, gate)
            if name != "resolve":
                self.assertIn("needs.resolve.outputs.publish == 'true'", gate)
                for output, context in (("run","run_id"),("attempt","run_attempt"),("sha","sha")):
                    binding = "needs.resolve.outputs.approved_"+output
                    self.assertIn(binding+" == github."+context, gate)
                    self.assertIn(binding, job["env"]["APPROVED_"+output.upper()])
            protected = name in ("resolve","register")
            self.assertEqual(job.get("environment"), "release-policy" if protected else None)
            steps = [step for step in job["steps"] if "secrets." in json.dumps(step)]
            self.assertEqual(len(steps), int(protected))
            if steps:
                self.assertIn("secrets.CD_POLICY_READ_TOKEN", steps[0]["env"]["CD_POLICY_READ_TOKEN"])
                self.assertNotIn("docker login", steps[0]["run"])
        self.assertNotIn("secrets.", json.dumps(pub.get("env", {})))

    def test_ci_graph_and_action_pins(self):
        jobs = self.ci["jobs"]
        self.assertEqual(set(jobs["gate"]["needs"]), set(jobs)-{"gate"})
        self.assertEqual(set(jobs["integration"]["needs"]), {"images","backend","frontend"})
        names = [j["name"] for k,j in jobs.items() if k != "images"]
        images = jobs["images"]
        names += [images["name"].replace("$"+"{{ matrix.service }}", item["service"])
                  for item in images["strategy"]["matrix"]["include"]]
        self.assertCountEqual(names, CHECKS)
        for workflow_data in (self.ci, self.publish):
            for job in workflow_data["jobs"].values():
                self.assertEqual(job["runs-on"], "ubuntu-latest")
                for step in job["steps"]:
                    if "uses" in step:
                        self.assertRegex(step["uses"], r"^actions/[a-z-]+@[0-9a-f]{40}$")
                        if step["uses"].startswith("actions/checkout@"):
                            self.assertEqual(str(step["with"]["persist-credentials"]).lower(), "false")


if __name__ == "__main__":
    unittest.main()

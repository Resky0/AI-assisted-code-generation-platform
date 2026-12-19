import unittest
from unittest.mock import patch
import branch_policy as policy


class PolicyTest(unittest.TestCase):
    def check(self, branch="fix/thing", base="dev", repo="org/repo", current=True, same=True, green=True):
        policy.validate({"head": {"ref": branch, "sha": "tip", "repo": {"full_name": repo}},
                         "base": {"ref": base, "sha": "base"}}, "org/repo",
                        lambda a, b: current and (a, b) == ("base", "tip"),
                        lambda b: same and b == "tip", lambda b: green and b == "tip")

    def test_task(self):
        for prefix in ("fix", "feat", "chore", "ci"):
            self.check(prefix + "/issue-1")
        for args in ({"current": False}, {"branch": "main"}, {"branch": "fix/"}):
            with self.assertRaises(ValueError):
                self.check(**args)

    def test_release(self):
        self.check("dev", "main")
        for args in ({"repo": "fork/repo"}, {"green": False}, {"same": False}):
            with self.assertRaises(ValueError):
                self.check("dev", "main", **args)
        with self.assertRaises(ValueError):
            self.check("fix/direct", "main")

    @patch.dict("os.environ", GITHUB_REPOSITORY="org/repo")
    @patch("branch_policy.subprocess.check_output")
    def test_only_successful_push_with_integration_counts(self, cli):
        run = b'{"workflow_runs":[{"head_sha":"tip","event":"push","head_branch":"dev","status":"completed","conclusion":"success","id":2}]}'
        for invalid in (b'{"workflow_runs":[]}', run.replace(b"tip", b"old"),
                        run.replace(b"push", b"pull_request"), run.replace(b"success", b"failure")):
            cli.return_value = invalid
            self.assertFalse(policy.integrated("tip"))
        cli.side_effect = [run, b'{"jobs":[]}', run, b'{"jobs":[{"name":"Compose integration","conclusion":"success"}]}']
        self.assertFalse(policy.integrated("tip"))
        self.assertTrue(policy.integrated("tip"))


if __name__ == "__main__":
    unittest.main()

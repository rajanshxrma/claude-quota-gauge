"""statusline_local.py: a person's own rows, drawn under the quota line."""
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class LocalRowsTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.scripts = os.path.join(self.home, ".claude", "scripts")
        os.makedirs(self.scripts)
        for path in glob.glob(os.path.join(REPO_ROOT, "bin", "*.py")):
            shutil.copy(path, self.scripts)

    def render(self, local=None):
        if local is not None:
            with open(os.path.join(self.scripts, "statusline_local.py"), "w") as f:
                f.write(local)
        env = dict(os.environ, HOME=self.home, USERPROFILE=self.home, CLAUDE_USAGE_OAUTH_PULL="0")
        payload = {"session_id": "s1", "rate_limits": {"five_hour": {"used_percentage": 42}}}
        r = subprocess.run([sys.executable, os.path.join(self.scripts, "statusline.py")],
                           input=json.dumps(payload), capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.split("\n")

    def test_rows_go_under_the_quota_line_and_empty_ones_are_left_out(self):
        without = self.render()
        lines = self.render("def rows(payload):\n    return ['one ' + payload['session_id'], '', None, 'two']\n")
        self.assertIn("42%", lines[0])
        self.assertEqual(lines[1:3], ["one s1", "two"])
        self.assertEqual(len(lines), len(without) + 2)

    def test_a_broken_file_says_so_and_costs_nothing_else(self):
        for local in ("def (", "x = 1\n", "raise SystemExit(3)\n", "def rows(p): raise ValueError('no\\nmore')\n"):
            lines = self.render(local)
            self.assertIn("42%", lines[0])
            self.assertTrue(lines[1].startswith("statusline_local.py: "), lines[1])
            self.assertIn("--resume s1", lines[2])


if __name__ == "__main__":
    unittest.main(verbosity=2)

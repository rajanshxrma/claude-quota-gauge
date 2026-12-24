"""install.sh over 0.33.0 copies the files a person had changed, and only those."""
import glob
import os
import shutil
import subprocess
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHIPPED = "b6c97e62613ba298d5659703336588964a05e16d"  # 0.33.0


class InstallBackupTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.claude = os.path.join(self.home, ".claude")
        for folder, there in (("bin", "scripts"), ("commands", "commands")):
            os.makedirs(os.path.join(self.claude, there))
            for name in self.git("ls-tree", "--name-only", f"{SHIPPED}:{folder}").decode().split():
                with open(os.path.join(self.claude, there, name), "wb") as f:
                    f.write(self.git("show", f"{SHIPPED}:{folder}/{name}"))
        self.edit("claude-quota-gauge-version", "0.33.0")

    def git(self, *args):
        return subprocess.run(["git", "-C", REPO_ROOT, *args], check=True, capture_output=True).stdout

    def edit(self, path, text):
        with open(os.path.join(self.claude, path), "a") as f:
            f.write(text)

    def install(self):
        r = subprocess.run([os.path.join(REPO_ROOT, "install.sh")], input="N\nN\n", capture_output=True, text=True,
                           env=dict(os.environ, HOME=self.home), timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout, sorted(glob.glob(os.path.join(self.claude, "*", "*.bak")))

    def test_changed_files_are_copied_and_the_line_says_where(self):
        self.edit("scripts/statusline.py", "# my own row\n")
        self.edit("commands/pending.md", "my own step\n")
        said, copies = self.install()
        self.assertEqual([os.path.basename(c).split(".20")[0] for c in copies], ["pending.md", "statusline.py"])
        for copy, mine in zip(copies, ("my own step\n", "# my own row\n")):
            with open(copy) as f:
                self.assertTrue(f.read().endswith(mine))
        line = next(li for li in said.split("\n") if "saved the files you had changed" in li)
        self.assertTrue(all(c in line for c in copies), line)

    def test_an_unchanged_install_leaves_no_copies(self):
        said, copies = self.install()
        self.assertEqual(copies, [])
        self.assertNotIn("saved the files", said)


if __name__ == "__main__":
    unittest.main(verbosity=2)

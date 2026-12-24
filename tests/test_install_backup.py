"""install.sh over 0.33.0 copies the files a person had changed, and only those;
over an update that was cut short, the install stays."""
import glob
import json
import os
import shutil
import subprocess
import sys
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

    def cut_short(self):
        """The mark and backup of an update that never finished."""
        script = os.path.join(self.claude, "scripts", "statusline.py")
        backup = os.path.join(self.claude, "claude-quota-gauge-previous")
        os.makedirs(os.path.join(backup, "scripts"))
        shutil.copy(script, os.path.join(backup, "scripts"))
        mark = os.path.join(backup, "in-progress.json")
        with open(mark, "w") as f:
            json.dump({script: 1_700_000_000_000_000_000}, f)
        return script, mark, os.path.join(backup, "scripts", "statusline.py")

    def test_the_next_session_does_not_undo_an_install(self):
        script, mark, backup = self.cut_short()
        for backup_is_there in (True, False):
            with self.subTest(backup_is_there=backup_is_there):
                if not backup_is_there:
                    os.remove(backup)
                    with open(mark, "w") as f:
                        json.dump({script: 1_700_000_000_000_000_000}, f)
                self.install()
                self.assertEqual(os.path.exists(backup), backup_is_there)
                env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE_QUOTA_GAUGE")}
                env.update(HOME=self.home, FAKE_GITHUB=self.home,
                           PYTHONPATH=os.path.join(REPO_ROOT, "tests", "fake_github"))
                hook = os.path.join(self.claude, "scripts", "update-check-session-hook.py")
                r = subprocess.run([sys.executable, hook], capture_output=True, text=True, env=env, timeout=30)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertNotIn("put back", r.stdout)
                with open(script, "rb") as f, open(os.path.join(REPO_ROOT, "bin", "statusline.py"), "rb") as g:
                    self.assertEqual(f.read(), g.read())

    def test_an_install_that_fails_leaves_the_mark(self):
        script, mark, _ = self.cut_short()
        os.remove(script)
        os.mkdir(script)
        r = subprocess.run([os.path.join(REPO_ROOT, "install.sh")], input="N\nN\n", capture_output=True, text=True,
                           env=dict(os.environ, HOME=self.home), timeout=60)
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue(os.path.exists(mark))


if __name__ == "__main__":
    unittest.main(verbosity=2)

"""The updater installs tagged releases only, checks them, and rolls back.

Every run uses a throwaway HOME and a local archive; nothing touches GitHub.
"""
import importlib.util
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPDATER = os.path.join(REPO_ROOT, "bin", "update-check-session-hook.py")
DRIVER = r"""
import importlib.util, sys
spec = importlib.util.spec_from_file_location("updater", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
archive = sys.argv[2]
def latest_release():
    if archive == "offline":
        raise OSError("offline")
    return None if archive == "none" else "0.2.0"
m._latest_release = latest_release
m._fetch_release = lambda version: open(archive, "rb").read()
m._wire = m._star_offer = lambda: ""
exec(sys.argv[3])
m._start_check = lambda wait: m.check()  # in this process, so the replacements above hold
m.main()
"""
# statusline.py can be replaced once, and not again.
NO_WAY_BACK = """
replace, seen = m._replace, []
def once(path, *rest):
    if path.endswith("/statusline.py"):
        seen.append(path)
        if len(seen) > 1:
            raise OSError("disk full")
    replace(path, *rest)
m._replace = once
"""
KILLED_IN_TRIAL = """
import os
pieces, asked = m._pieces_that_run, []
def killed():
    asked.append(1)
    if len(asked) > 1:
        os.kill(os.getpid(), 9)
    return pieces()
m._pieces_that_run = killed
"""
FAKE_GITHUB = os.path.join(REPO_ROOT, "tests", "fake_github")
GOOD = "import usage_common\nprint(usage_common.V)\n"


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = self._tmp.name
        self.claude = os.path.join(self.home, ".claude")
        self.scripts = os.path.join(self.claude, "scripts")
        os.makedirs(self.scripts)
        os.makedirs(os.path.join(self.claude, "commands"))
        self.put("statusline.py", GOOD)
        self.put("usage_common.py", "V = 1\n")
        with open(os.path.join(self.claude, "claude-quota-gauge-version"), "w") as f:
            f.write("0.1.0")

    def tearDown(self):
        self._tmp.cleanup()

    def put(self, name, text):
        with open(os.path.join(self.scripts, name), "w") as f:
            f.write(text)

    def get(self, *parts):
        with open(os.path.join(self.claude, *parts)) as f:
            return f.read()

    def archive(self, version="0.2.0", **files):
        contents = {"VERSION": version, "bin/statusline.py": GOOD, "bin/usage_common.py": "V = 2\n",
                    "bin/update-check-session-hook.py": "pass\n", "bin/new.py": "pass\n",
                    "commands/progress.md": "text\n"}
        contents.update({k.replace("__", "/") + ".py": v for k, v in files.items()})
        path = os.path.join(self.home, "release.tar.gz")
        with tarfile.open(path, "w:gz") as tar:
            for name, text in contents.items():
                info = tarfile.TarInfo("claude-quota-gauge-0.2.0/" + name)
                info.size = len(text)
                tar.addfile(info, io.BytesIO(text.encode()))
        return path

    def run_updater(self, archive, first="", exits=0):
        env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE_QUOTA_GAUGE")}
        env.update(HOME=self.home, USERPROFILE=self.home)
        r = subprocess.run([sys.executable, "-c", DRIVER, UPDATER, archive, first],
                           capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(r.returncode, exits, r.stderr)
        return r.stdout

    def next_check_in_hours(self):
        last = json.loads(self.get("scripts", "claude-quota-gauge-update-check.json"))["last_checked_at"]
        due = datetime.fromisoformat(last) + timedelta(hours=24)
        return (due - datetime.now(timezone.utc)).total_seconds() / 3600

    def assert_untouched(self):
        self.assertEqual(self.get("claude-quota-gauge-version"), "0.1.0")
        self.assertEqual(self.get("scripts", "usage_common.py"), "V = 1\n")
        self.assertFalse(os.path.exists(os.path.join(self.scripts, "new.py")))

    def test_installs_the_release_and_keeps_the_previous_files(self):
        self.assertIn("auto-updated 0.1.0 -> 0.2.0", self.run_updater(self.archive()))
        self.assertEqual(self.get("claude-quota-gauge-version"), "0.2.0")
        self.assertEqual(self.get("scripts", "usage_common.py"), "V = 2\n")
        self.assertEqual(self.get("claude-quota-gauge-previous", "scripts", "usage_common.py"), "V = 1\n")
        self.assertGreater(self.next_check_in_hours(), 23)

    def test_a_missing_commands_folder_is_made(self):
        os.rmdir(os.path.join(self.claude, "commands"))
        self.assertIn("auto-updated 0.1.0 -> 0.2.0", self.run_updater(self.archive()))
        self.assertEqual(self.get("commands", "progress.md"), "text\n")

    def test_with_nothing_released_it_installs_nothing_and_says_nothing(self):
        self.assertEqual(self.run_updater("none"), "")
        self.assert_untouched()

    def test_a_tag_holding_another_version_is_refused(self):
        self.assertIn("holds version 0.3.0", self.run_updater(self.archive(version="0.3.0")))
        self.assert_untouched()
        self.assertGreater(self.next_check_in_hours(), 23)

    def test_a_script_that_does_not_compile_is_refused(self):
        self.assertIn("does not compile", self.run_updater(self.archive(bin__new="def (")))
        self.assert_untouched()

    def test_a_status_line_that_does_not_run_is_rolled_back(self):
        self.assertIn("put back", self.run_updater(self.archive(bin__usage_common="raise RuntimeError\n")))
        self.assert_untouched()

    def test_a_file_that_cannot_be_put_back_does_not_stop_the_others(self):
        said = self.run_updater(self.archive(bin__usage_common="raise RuntimeError\n"), first=NO_WAY_BACK)
        self.assertIn("could not put back statusline.py, copies are in", said)
        self.assert_untouched()
        self.put("statusline.py", "broken")
        self.assertIn("the previous version was put back", self.run_updater("offline"))
        self.assertEqual(self.get("scripts", "statusline.py"), GOOD)
        self.assertEqual(self.run_updater("offline"), "")

    def test_an_update_killed_during_its_trial_is_undone_first(self):
        broken = self.archive(bin__usage_common="raise RuntimeError\n")
        self.run_updater(broken, first=KILLED_IN_TRIAL, exits=-9)
        self.assertIn("raise", self.get("scripts", "usage_common.py"))
        said = self.run_updater(broken)
        self.assertIn("an update was cut short; the previous version was put back", said)
        self.assertIn("the new statusline.py did not run", said)
        self.assert_untouched()
        self.assertEqual(self.get("claude-quota-gauge-previous", "scripts", "usage_common.py"), "V = 1\n")
        self.assertEqual(self.run_updater(broken), "")

    def test_a_session_started_during_a_trial_does_not_start_another(self):
        """It sees the update in progress, and gets the lock once that is over."""
        broken = self.archive(bin__usage_common="raise RuntimeError\n")
        self.assertIn("did not run", self.run_updater(broken))
        self.run_updater(broken, first="m.main = m.check")
        self.assertFalse(os.path.exists(os.path.join(self.scripts, "claude-quota-gauge-update-message.txt")))
        self.assertGreater(self.next_check_in_hours(), 23)

    def test_a_rolled_back_script_does_not_run_the_broken_bytecode(self):
        """Python reuses bytecode when a file's size and second both match."""
        good, bad = "V = 1  # padding\n", "raise SystemExit\n"
        self.assertEqual(len(good), len(bad))
        self.put("usage_common.py", good)
        path = os.path.join(self.scripts, "usage_common.py")
        os.utime(path, (1_700_000_000, 1_700_000_000))
        self.assertIn("put back", self.run_updater(self.archive(bin__usage_common=bad)))
        self.assertEqual(self.get("scripts", "usage_common.py"), good)
        self.assertEqual(os.stat(path).st_mtime, 1_700_000_000)
        r = subprocess.run([sys.executable, os.path.join(self.scripts, "statusline.py")], capture_output=True,
                           text=True, env=dict(os.environ, HOME=self.home), timeout=30)
        self.assertEqual((r.returncode, r.stdout), (0, "1\n"), r.stderr)

    def test_a_piece_the_status_line_hides_is_rolled_back_too(self):
        """A crash, silence with exit 0, and a line that lost its number."""
        self.put("usage-statusline.py", "print('5h: 37%')\n")
        for new, broken in (("raise RuntimeError\n", "quota percentage, usage-statusline.py"),
                            ("pass\n", "quota percentage, usage-statusline.py"),
                            ("print('5h:')\n", "quota percentage")):
            state = os.path.join(self.scripts, "claude-quota-gauge-update-check.json")
            if os.path.exists(state):
                os.remove(state)
            said = self.run_updater(self.archive(**{"bin__usage-statusline": new}))
            self.assertIn(f"the new {broken} did not run", said)
            self.assert_untouched()

    def test_an_update_slower_than_the_hook_limit_still_lands(self):
        """The real two-process path: the hook returns inside its 8 seconds,
        the update finishes after it, and the next session is told once."""
        github = os.path.join(self.home, "github")
        os.makedirs(github)
        os.replace(self.archive(), os.path.join(github, "v0.2.0.tar.gz"))
        for name, text in (("latest", "0.2.0"), ("delay", "3.5")):
            with open(os.path.join(github, name), "w") as f:
                f.write(text)
        env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE_QUOTA_GAUGE")}
        env.update(HOME=self.home, USERPROFILE=self.home, PYTHONPATH=FAKE_GITHUB, FAKE_GITHUB=github)

        def session():
            return subprocess.run([sys.executable, UPDATER], capture_output=True, text=True, env=env, timeout=8)
        first = session()
        self.assertEqual((first.returncode, first.stdout), (0, ""))
        message = os.path.join(self.scripts, "claude-quota-gauge-update-message.txt")
        deadline = time.time() + 30
        while not os.path.exists(message) and time.time() < deadline:
            time.sleep(0.1)
        self.assertEqual(self.get("claude-quota-gauge-version"), "0.2.0")
        self.assertIn("auto-updated 0.1.0 -> 0.2.0", session().stdout)
        self.assertEqual(session().stdout, "")

    def test_a_command_marked_keep_and_local_rows_survive(self):
        mine = "my own text\n<!-- claude-quota-gauge: keep -->\n"
        path = os.path.join(self.claude, "commands", "progress.md")
        with open(path, "w") as f:
            f.write(mine)
        self.put("statusline_local.py", "def rows(payload): return ['mine']\n")
        self.assertIn("auto-updated", self.run_updater(self.archive()))
        self.assertEqual(self.get("commands", "progress.md"), mine)
        self.assertIn("mine", self.get("scripts", "statusline_local.py"))

    def test_nothing_shipped_claims_a_local_name_or_mark(self):
        self.assertFalse(os.path.exists(os.path.join(REPO_ROOT, "bin", "statusline_local.py")))
        for name in os.listdir(os.path.join(REPO_ROOT, "commands")):
            with open(os.path.join(REPO_ROOT, "commands", name)) as f:
                self.assertNotIn("claude-quota-gauge: keep", f.read())

    def test_an_unfinished_check_is_retried_in_an_hour(self):
        self.assertEqual(self.run_updater("offline"), "")
        self.assertLess(self.next_check_in_hours(), 1.01)

    def test_a_network_that_never_answers_is_waited_for_once(self):
        github = os.path.join(self.home, "github")
        os.makedirs(github)
        with open(os.path.join(github, "delay"), "w") as f:
            f.write("6")
        env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE_QUOTA_GAUGE")}
        env.update(HOME=self.home, USERPROFILE=self.home, PYTHONPATH=FAKE_GITHUB, FAKE_GITHUB=github)
        state = os.path.join(self.scripts, "claude-quota-gauge-update-check.json")
        took = []
        for _ in range(2):
            start = time.time()
            subprocess.run([sys.executable, UPDATER], env=env, check=True, timeout=8)
            took.append(time.time() - start)
            with open(state) as f:
                left = json.load(f)
            self.assertTrue(left["unfinished"])
            with open(state, "w") as f:  # an hour later
                json.dump(dict(left, last_checked_at="2026-01-01T00:00:00+00:00"), f)
        self.assertGreater(took[0], 4.5)
        self.assertLess(took[1], 3)
        time.sleep(7)  # the detached checks end before the throwaway HOME goes


if __name__ == "__main__":
    unittest.main(verbosity=2)

"""Tests for 0.29.0: updates install everything, new hooks included.

bin/wire_settings.py holds one table of every hook the current version
expects; install.sh runs it, and the daily updater imports it after an
update and at each session start, so a hook a release adds is wired without
anyone re-cloning or running a command.

Run with:  python3 -m unittest discover -s tests -v

Every run uses a throwaway HOME; the updater's network calls are replaced
in-process, so nothing here touches GitHub.
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(REPO_ROOT, "bin")
UPDATER = os.path.join(BIN, "update-check-session-hook.py")


def load_wire():
    spec = importlib.util.spec_from_file_location("wire_settings_under_test", os.path.join(BIN, "wire_settings.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ws = load_wire()


def read(path):
    with open(path) as f:
        return f.read()


class Home(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = self._tmp.name
        self.claude = os.path.join(self.home, ".claude")
        self.scripts = os.path.join(self.claude, "scripts")
        os.makedirs(self.scripts)
        self.settings_path = os.path.join(self.claude, "settings.json")
        self.marker = os.path.join(self.claude, "claude-quota-gauge-version")

    def tearDown(self):
        self._tmp.cleanup()

    def write_settings(self, data):
        with open(self.settings_path, "w") as f:
            json.dump(data, f)

    def settings(self):
        with open(self.settings_path) as f:
            return json.load(f)

    def entries(self, script, settings=None):
        settings = settings or self.settings()
        return [(event, group.get("matcher"), h)
                for event, groups in settings.get("hooks", {}).items() for group in groups
                for h in group.get("hooks", []) if script in h.get("command", "")]

    def set_version(self, v):
        with open(self.marker, "w") as f:
            f.write(v)

    def a_0_27_install(self, extra_hooks=None):
        """settings.json as install.sh 0.27.0 left it: every hook before the
        activity hook, plus anything the person wrote."""
        hooks = {}
        for e in ws.HOOKS:
            if e["script"] != "work-activity-hook.py":
                hooks.setdefault(e["event"], []).append(ws._hook_group(e, "~/.claude/scripts"))
        for event, group in (extra_hooks or {}).items():
            hooks.setdefault(event, []).append(group)
        self.write_settings({"statusLine": {"type": "command", "command": "python3 ~/.claude/scripts/statusline.py",
                                            "refreshInterval": 2},
                             "model": "opus", "permissions": {"allow": ["Bash(ls:*)"]}, "hooks": hooks})
        self.set_version("0.29.0")


class WireTest(Home):
    def test_fresh_settings_get_each_hook_once(self):
        added = ws.wire(self.settings_path, version="0.29.0", statusline=True)
        self.assertEqual(len(added), len(ws.HOOKS))
        s = self.settings()
        for e in ws.HOOKS:
            self.assertEqual(sum(1 for ev, _, _ in self.entries(e["script"], s) if ev == e["event"]), 1, ws.key(e))
        self.assertEqual(s["statusLine"]["refreshInterval"], 2)
        found = self.entries("work-activity-hook.py", s)
        self.assertEqual(sorted(ev for ev, _, _ in found),
                         ["PostToolUse", "PostToolUseFailure", "PreToolUse", "Stop", "UserPromptSubmit"])
        self.assertTrue(all(h.get("async") is True for _, _, h in found))

    def test_a_second_run_adds_nothing(self):
        ws.wire(self.settings_path, version="0.29.0", statusline=True)
        before = self.settings()
        again = ws.wire(self.settings_path, version="0.29.0", statusline=True)
        self.assertEqual(list(again), [])
        self.assertIsNone(again.statusline)
        self.assertEqual(self.settings(), before)

    def test_user_hooks_and_settings_survive_untouched(self):
        mine = {"hooks": [{"type": "command", "command": "echo mine", "timeout": 3}]}
        self.a_0_27_install({"Stop": mine, "PostToolUse": {"matcher": "Edit", "hooks": [{"type": "command",
                                                                                          "command": "lint.sh"}]}})
        before = self.settings()
        ws.wire(self.settings_path, version="0.29.0")
        after = self.settings()
        self.assertEqual(after["hooks"]["Stop"][0], mine)
        self.assertEqual(after["hooks"]["PostToolUse"][1]["hooks"][0]["command"], "lint.sh")
        for k in ("statusLine", "model", "permissions"):
            self.assertEqual(after[k], before[k])
        for event, groups in before["hooks"].items():
            self.assertEqual(after["hooks"][event][:len(groups)], groups, event)

    def test_a_hook_wired_by_hand_under_another_path_counts_as_present(self):
        self.write_settings({"hooks": {"Stop": [{"hooks": [{"type": "command",
                             "command": "/usr/bin/python3 \"$HOME/.claude/scripts/work-activity-hook.py\""}]}]}})
        added = ws.wire(self.settings_path, version="0.29.0")
        self.assertNotIn("Stop", [a["event"] for a in added if a["script"] == "work-activity-hook.py"])
        self.assertEqual(len(self.settings()["hooks"]["Stop"]), 1)

    def test_backup_is_written_once_per_version(self):
        self.a_0_27_install()
        original = read(self.settings_path)
        added = ws.wire(self.settings_path, version="0.29.0")
        backup = self.settings_path + ".pre-0.29.0.bak"
        self.assertEqual(added.backup, backup)
        self.assertEqual(read(backup), original)
        # a later change under the same version keeps the first backup
        s = self.settings()
        del s["hooks"]["Stop"]
        self.write_settings(s)
        ws.wire(self.settings_path, version="0.29.0")
        self.assertEqual(read(backup), original)

    def test_nothing_to_add_writes_nothing(self):
        ws.wire(self.settings_path, version="0.29.0", statusline=True)
        mtime = os.stat(self.settings_path).st_mtime_ns
        ws.wire(self.settings_path, version="0.29.0")
        self.assertEqual(os.stat(self.settings_path).st_mtime_ns, mtime)
        self.assertFalse(os.path.exists(self.settings_path + ".pre-0.29.0.bak"))

    def test_dry_run_writes_nothing(self):
        self.a_0_27_install()
        before = read(self.settings_path)
        added = ws.wire(self.settings_path, dry_run=True, version="0.29.0")
        self.assertEqual(len(added), 5)
        self.assertEqual(read(self.settings_path), before)
        self.assertFalse(os.path.exists(self.settings_path + ".pre-0.29.0.bak"))

    def test_a_broken_settings_file_is_left_alone(self):
        with open(self.settings_path, "w") as f:
            f.write("{ not json")
        with self.assertRaises(ValueError):
            ws.wire(self.settings_path, version="0.29.0")
        self.assertEqual(read(self.settings_path), "{ not json")

    def test_a_symlinked_settings_file_stays_a_symlink(self):
        real = os.path.join(self.home, "dotfiles-settings.json")
        with open(real, "w") as f:
            json.dump({}, f)
        os.symlink(real, self.settings_path)
        ws.wire(self.settings_path, version="0.29.0")
        self.assertTrue(os.path.islink(self.settings_path))
        with open(real) as f:
            self.assertIn("hooks", json.load(f))

    def test_the_updater_leaves_out_a_hook_the_person_removed(self):
        ws.wire(self.settings_path, version="0.29.0", statusline=True)  # install.sh
        s = self.settings()
        s["hooks"]["PostToolUse"] = [g for g in s["hooks"]["PostToolUse"]
                                     if "work-activity-hook.py" not in json.dumps(g)]
        self.write_settings(s)
        added = ws.wire(self.settings_path, version="0.29.0", respect_removals=True)
        self.assertEqual(list(added), [])
        self.assertEqual(len(self.entries("work-activity-hook.py")), 4)
        # install.sh, run on purpose, puts it back
        again = ws.wire(self.settings_path, version="0.29.0", statusline=True)
        self.assertEqual([(a["event"], a["script"]) for a in again], [("PostToolUse", "work-activity-hook.py")])

    def test_an_install_before_the_ledger_gets_the_new_hooks_only(self):
        """A 0.27.0 install the person trimmed (no theme-watch hook): the
        updater wires the activity hook and leaves theme-watch out."""
        self.a_0_27_install()
        s = self.settings()
        s["hooks"]["UserPromptSubmit"] = [g for g in s["hooks"]["UserPromptSubmit"]
                                          if "theme-watch" not in json.dumps(g)]
        self.write_settings(s)
        added = ws.wire(self.settings_path, version="0.29.0", respect_removals=True)
        self.assertEqual(sorted({a["script"] for a in added}), ["work-activity-hook.py"])
        self.assertEqual(len(added), 5)
        self.assertEqual(self.entries("theme-watch-prompt-hook.py"), [])
        self.assertEqual(list(ws.wire(self.settings_path, version="0.29.0", respect_removals=True)), [])

    def test_summary_names_the_hook(self):
        one = [{"event": "PostToolUse", "script": "work-activity-hook.py"}]
        self.assertEqual(ws.summary(one), "PostToolUse hook work-activity-hook.py")
        many = [{"event": e, "script": "work-activity-hook.py"} for e in ("UserPromptSubmit", "PostToolUse", "Stop")]
        self.assertEqual(ws.summary(many), "work-activity-hook.py on UserPromptSubmit, PostToolUse and Stop")


DRIVER = r"""
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location("updater", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
remote = sys.argv[2]
def fetch(url):
    if url.endswith("/VERSION"):
        return remote
    raise RuntimeError("no network in tests")
m._fetch_text = fetch
def apply_update(version):
    # stands in for the download: the new files land in ~/.claude/scripts
    import shutil, glob, os
    for p in glob.glob(os.path.join(sys.argv[3], "*.py")):
        shutil.copy(p, m.SCRIPTS)
    return 21
m._apply_update = apply_update
m._star_offer = lambda: ""
m.main()
"""


class UpdaterTest(Home):
    def run_updater(self, remote="0.29.0", fresh_check=True, **env):
        if not fresh_check:
            with open(os.path.join(self.scripts, "claude-quota-gauge-update-check.json"), "w") as f:
                json.dump({"last_checked_at": "2999-01-01T00:00:00+00:00"}, f)
        e = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE_QUOTA_GAUGE")}
        e.update({"HOME": self.home, "USERPROFILE": self.home}, **env)
        r = subprocess.run([sys.executable, "-c", DRIVER, UPDATER, remote, BIN],
                           capture_output=True, text=True, env=e, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        if not r.stdout.strip():
            return ""
        return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]

    def old_files_on_disk(self):
        """What the 0.28.0 updater leaves: the 0.29.0 files, marker 0.29.0."""
        for name in ("wire_settings.py",):
            with open(os.path.join(BIN, name)) as src, open(os.path.join(self.scripts, name), "w") as dst:
                dst.write(src.read())

    def test_reconcile_wires_a_missing_hook_when_already_up_to_date(self):
        self.a_0_27_install()
        self.old_files_on_disk()
        context = self.run_updater(remote="0.29.0")
        self.assertEqual(len(self.entries("work-activity-hook.py")), 5)
        self.assertIn("wired work-activity-hook.py on UserPromptSubmit", context)
        self.assertIn("settings.json.pre-0.29.0.bak", context)
        self.assertIn("next session", context)
        self.assertIn("CLAUDE_QUOTA_GAUGE_AUTO_WIRE=0", context)
        self.assertTrue(os.path.exists(self.settings_path + ".pre-0.29.0.bak"))
        # the next session: nothing more to add, nothing said
        self.assertEqual(self.run_updater(remote="0.29.0"), "")
        self.assertEqual(len(self.entries("work-activity-hook.py")), 5)

    def test_reconcile_runs_between_daily_checks(self):
        self.a_0_27_install()
        self.old_files_on_disk()
        context = self.run_updater(fresh_check=False)
        self.assertIn("wired work-activity-hook.py", context)

    def test_auto_update_wires_after_download(self):
        self.a_0_27_install()
        self.set_version("0.28.0")  # wire_settings.py is not on disk yet: the download brings it
        context = self.run_updater(remote="0.29.0")
        with open(self.marker) as f:
            self.assertEqual(f.read(), "0.29.0")
        self.assertEqual(len(self.entries("work-activity-hook.py")), 5)
        self.assertIn("auto-updated 0.28.0 -> 0.29.0", context)
        self.assertIn("wired work-activity-hook.py", context)
        self.assertIn("settings.json.pre-0.29.0.bak", context)
        self.assertNotIn("install.sh", context)

    def test_auto_wire_zero_wires_nothing(self):
        self.a_0_27_install()
        self.old_files_on_disk()
        before = read(self.settings_path)
        self.assertEqual(self.run_updater(CLAUDE_QUOTA_GAUGE_AUTO_WIRE="0"), "")
        self.assertEqual(read(self.settings_path), before)

    def test_auto_wire_zero_in_the_env_file_wires_nothing(self):
        self.a_0_27_install()
        self.set_version("0.28.0")
        with open(os.path.join(self.claude, "claude-quota-gauge.env"), "w") as f:
            f.write("# CLAUDE_QUOTA_GAUGE_AUTO_UPDATE=0\nCLAUDE_QUOTA_GAUGE_AUTO_WIRE=0\n")
        before = read(self.settings_path)
        context = self.run_updater(remote="0.29.0")
        self.assertIn("auto-updated 0.28.0 -> 0.29.0", context)  # scripts still update
        self.assertNotIn("wired", context)
        self.assertEqual(read(self.settings_path), before)

    def test_auto_update_zero_wires_nothing(self):
        self.a_0_27_install()
        self.old_files_on_disk()
        before = read(self.settings_path)
        self.assertEqual(self.run_updater(CLAUDE_QUOTA_GAUGE_AUTO_UPDATE="0"), "")
        self.assertEqual(read(self.settings_path), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)

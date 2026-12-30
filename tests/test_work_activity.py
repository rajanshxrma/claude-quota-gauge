"""Tests for 0.28.0: the automatic activity row and the session-start line.

The work progress row used to appear only after something ran
`work-progress.py set` for the session, so on a fresh install, where nothing
asks a session to, the status line never showed it. These tests hold the
two ways that is now covered: the activity hook (bin/work-activity-hook.py)
records each session's tool calls and the status line draws a row from that
record whenever no bar is showing, and the SessionStart hook tells every
session the bar exists and how to set it.

Run with:  python3 -m unittest discover -s tests -v

Same isolation as the rest of the suite: every script runs against a
throwaway HOME with CLAUDE_USAGE_*, CLAUDE_CODE_SESSION_ID, NO_COLOR and
COLUMNS stripped from the inherited environment.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(REPO_ROOT, "bin")
HOOK = os.path.join(BIN, "work-activity-hook.py")
PROGRESS = os.path.join(BIN, "work-progress.py")
STATUSLINE = os.path.join(BIN, "statusline.py")
SESSION_HOOK = os.path.join(BIN, "usage-session-hook.py")
INSTALL = os.path.join(REPO_ROOT, "install.sh")
STRIPPED = {"CLAUDE_CODE_SESSION_ID", "NO_COLOR", "CLICOLOR_FORCE", "COLUMNS"}
ANSI = re.compile("\x1b\\[[0-9;]*m")


def env_for(home, extra=None):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("CLAUDE_USAGE") and k not in STRIPPED}
    env.update({"HOME": home, "USERPROFILE": home, "PYTHONUTF8": "1", "COLUMNS": "200",
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "CLAUDE_USAGE_OAUTH_PULL": "0"})  # no network, no keychain
    env.update(extra or {})
    return env


class Home(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = self._tmp.name
        self.scripts = os.path.join(self.home, ".claude", "scripts")
        self.projects = os.path.join(self.home, ".claude", "projects", "-proj")
        os.makedirs(self.scripts)
        os.makedirs(self.projects)
        self.transcript = os.path.join(self.projects, "s1.jsonl")
        with open(self.transcript, "w") as f:
            f.write("{}\n")

    def tearDown(self):
        self._tmp.cleanup()

    # -- helpers ---------------------------------------------------------
    def hook(self, event, tool=None, use_id=None, sid="s1", env=None, raw=None):
        payload = raw if raw is not None else json.dumps(
            {"session_id": sid, "transcript_path": self.transcript, "hook_event_name": event,
             "tool_name": tool, "tool_use_id": use_id})
        r = subprocess.run([sys.executable, HOOK], input=payload, capture_output=True, text=True,
                           encoding="utf-8", env=env_for(self.home, env), timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "")
        return r

    def record_path(self, sid="s1"):
        return os.path.join(self.scripts, f"work-activity-{sid}.json")

    def record(self, sid="s1"):
        with open(self.record_path(sid), encoding="utf-8") as f:
            return json.load(f)

    def shift(self, sid="s1", **seconds_ago):
        """Moves recorded times into the past: started_at=300 means the run
        started 300 seconds earlier than recorded."""
        rec = self.record(sid)
        for key, ago in seconds_ago.items():
            if rec.get(key) is not None:
                rec[key] -= ago
        with open(self.record_path(sid), "w", encoding="utf-8") as f:
            json.dump(rec, f)

    def row(self, sid="s1", env=None, color=False):
        code = (f"import sys; sys.path.insert(0, {BIN!r})\n"
                "import usage_common as u\n"
                "from datetime import datetime, timezone\n"
                f"print(u.work_progress_line({sid!r}, datetime.now(timezone.utc), {self.transcript!r}))")
        extra = dict({} if color else {"NO_COLOR": "1"}, **(env or {}))
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                           encoding="utf-8", env=env_for(self.home, extra), timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.rstrip("\n")

    def statusline(self, sid="s1", env=None):
        payload = json.dumps({"session_id": sid, "transcript_path": self.transcript,
                              "model": {"id": "claude-opus-5-5", "display_name": "Opus 5.5"},
                              "rate_limits": {"five_hour": {"used_percentage": 12, "resets_at": 1893456000},
                                              "seven_day": {"used_percentage": 30, "resets_at": 1893456000}}})
        r = subprocess.run([sys.executable, STATUSLINE], input=payload, capture_output=True, text=True,
                           encoding="utf-8", env=env_for(self.home, dict({"NO_COLOR": "1"}, **(env or {}))),
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return ANSI.sub("", r.stdout).split("\n")

    def wp(self, *args, sid="s1"):
        return subprocess.run([sys.executable, PROGRESS] + list(args) + ["--session", sid],
                              capture_output=True, text=True, encoding="utf-8",
                              env=env_for(self.home, {"CLAUDE_USAGE_PROGRESS_LIVE": "0"}), timeout=30)

    def run_of(self, calls=3, tool="Read", running=None):
        """A turn: a prompt, `calls` finished tool calls, and optionally a
        tool still running."""
        self.hook("UserPromptSubmit")
        for i in range(calls):
            self.hook("PreToolUse", tool, f"id{i}")
            self.hook("PostToolUse", tool, f"id{i}")
        if running:
            self.hook("PreToolUse", running, "running")


class FreshInstallTest(Home):
    def test_a_fresh_install_with_nothing_recorded_draws_two_rows(self):
        lines = self.statusline()
        self.assertEqual(len(lines), 2, lines)

    def test_a_session_using_tools_gets_a_third_row_with_no_bar_set(self):
        self.run_of(calls=4, running="Bash")
        self.shift(started_at=300)
        lines = self.statusline()
        self.assertEqual(len(lines), 3, lines)
        self.assertRegex(lines[2], r"^working · 5m \d\ds in · 4 calls · ▸ Bash [◐◓◑◒○]$")


class RowTest(Home):
    def test_tool_in_flight_then_last_tool(self):
        self.run_of(calls=2, running="Bash")
        self.shift(started_at=125)
        self.assertIn("▸ Bash", self.row())
        self.hook("PostToolUse", "Bash", "running")
        row = self.row()
        self.assertIn("3 calls", row)
        self.assertIn("last Bash", row)
        self.assertNotIn("▸", row)

    def test_one_call_is_singular(self):
        self.run_of(calls=1)
        self.shift(started_at=60)
        self.assertIn("· 1 call ·", self.row())

    def test_never_claims_a_percentage_or_a_time_left(self):
        self.run_of(calls=5, running="Edit")
        self.shift(started_at=900)
        row = self.row()
        self.assertNotIn("%", row)
        self.assertNotIn("left", row)
        self.assertNotIn("finishing", row)

    def test_a_turn_younger_than_twenty_seconds_draws_nothing(self):
        self.run_of(calls=3, running="Read")
        self.assertEqual(self.row(), "")

    def test_a_prompt_with_no_tool_calls_draws_nothing(self):
        self.hook("UserPromptSubmit")
        self.assertEqual(self.row(), "")

    def test_quiet_mark_after_the_quiet_threshold(self):
        self.run_of(calls=2, running="Bash")
        self.shift(started_at=1500, updated_at=1300)
        self.assertIn("⚠ quiet 21m", self.row())
        self.assertNotIn("quiet", self.row(env={"CLAUDE_USAGE_PROGRESS_QUIET_MIN": "0"}))

    def test_stop_shows_done_then_hides_after_done_min(self):
        self.run_of(calls=6)
        self.shift(started_at=600)
        self.hook("Stop")
        row = self.row()
        self.assertEqual(row, "last turn · ✓ done in 10m · 6 calls")
        self.shift(stopped_at=31 * 60, started_at=31 * 60)
        self.assertEqual(self.row(), "")

    def test_a_short_turn_leaves_no_done_row(self):
        self.run_of(calls=2)
        self.shift(started_at=30)
        self.hook("Stop")
        self.assertEqual(self.row(), "")

    def test_next_prompt_starts_a_new_run(self):
        self.run_of(calls=6)
        self.shift(started_at=600)
        self.hook("Stop")
        self.hook("UserPromptSubmit")
        self.assertEqual(self.row(), "")
        self.hook("PreToolUse", "Grep", "g1")
        self.hook("PostToolUse", "Grep", "g1")
        self.shift(started_at=40)
        row = self.row()
        self.assertIn("1 call", row)
        self.assertIn("last Grep", row)

    def test_hidden_after_stale_hours_once_the_session_is_quiet(self):
        self.run_of(calls=2, running="Bash")
        self.shift(started_at=9 * 3600, updated_at=9 * 3600)
        old = time.time() - 9 * 3600
        os.utime(self.transcript, (old, old))
        self.assertEqual(self.row(), "")

    def test_mcp_tool_names_read_short(self):
        self.run_of(calls=1, running="mcp__claude-in-chrome__computer")
        self.shift(started_at=60)
        self.assertIn("▸ claude-in-chrome/computer", self.row())

    def test_narrow_terminal_never_wraps(self):
        self.run_of(calls=12, running="mcp__some-server__a_tool_with_a_long_name")
        self.shift(started_at=4000, updated_at=1500)
        for cols in (30, 40, 60):
            row = self.row(env={"COLUMNS": str(cols)})
            self.assertLessEqual(len(row), cols - 4, (cols, row))

    def test_ascii_glyphs(self):
        self.run_of(calls=2, running="Bash")
        self.shift(started_at=1500, updated_at=1300)
        row = self.row(env={"CLAUDE_USAGE_PROGRESS_ASCII": "1"})
        self.assertTrue(row.isascii(), row)
        self.assertIn("> Bash", row)
        self.assertIn("! quiet", row)

    def test_one_calm_hue_and_nothing_dimmed(self):
        self.run_of(calls=3, running="Bash")
        self.shift(started_at=120)
        row = self.row(color=True)
        codes = set(re.findall("\x1b\\[([0-9;]*)m", row)) - {"0"}
        self.assertTrue(codes)
        for code in codes:
            self.assertIn("38;5;63", code)  # the calm middle tone, on every piece
        self.assertNotIn("\x1b[2m", row)


class ManualBarWinsTest(Home):
    def test_a_set_bar_replaces_the_activity_row(self):
        self.run_of(calls=4, running="Bash")
        self.shift(started_at=300)
        self.assertEqual(self.wp("set", "release", "--steps", "a,b").returncode, 0)
        row = self.row()
        self.assertTrue(row.startswith("release"), row)
        self.assertNotIn("working", row)
        lines = self.statusline()
        self.assertEqual(len(lines), 3, lines)
        self.assertTrue(lines[2].startswith("release"), lines)

    def test_clearing_the_bar_brings_the_activity_row_back(self):
        self.run_of(calls=4, running="Bash")
        self.shift(started_at=300)
        self.wp("set", "release", "--steps", "a,b")
        self.wp("clear")
        self.assertTrue(self.row().startswith("working"))

    def test_a_bar_finished_long_ago_gives_way_to_the_activity_row(self):
        self.run_of(calls=4, running="Bash")
        self.shift(started_at=300)
        now = time.time()
        with open(os.path.join(self.scripts, "work-progress-s1.json"), "w") as f:
            json.dump({"session": "s1", "label": "old", "steps": ["a"], "finished": {"a": now - 7200},
                       "started_at": now - 9000, "updated_at": now - 7200}, f)
        self.assertTrue(self.row().startswith("working"), self.row())

    def test_status_shows_the_activity_row_when_no_bar_is_set(self):
        self.run_of(calls=4, running="Bash")
        self.shift(started_at=300)
        out = self.wp("status").stdout
        self.assertIn("no progress bar is set for this session", out)
        # Run inside a repo the row leads with the repo and its last commit
        # (0.30.0), so the two words are checked apart.
        self.assertIn("activity", out)
        self.assertIn("working", out)


class SwitchOffTest(Home):
    def test_auto_zero_in_the_environment_records_nothing(self):
        self.hook("PreToolUse", "Bash", "b", env={"CLAUDE_USAGE_PROGRESS_AUTO": "0"})
        self.assertFalse(os.path.exists(self.record_path()))

    def test_auto_zero_in_the_env_file_records_nothing(self):
        with open(os.path.join(self.home, ".claude", "claude-quota-gauge.env"), "w") as f:
            f.write("# comment\nCLAUDE_USAGE_PROGRESS_AUTO=0\n")
        self.hook("PreToolUse", "Bash", "b")
        self.assertFalse(os.path.exists(self.record_path()))

    def test_auto_zero_hides_an_existing_record(self):
        self.run_of(calls=4, running="Bash")
        self.shift(started_at=300)
        self.assertEqual(self.row(env={"CLAUDE_USAGE_PROGRESS_AUTO": "0"}), "")


class HookRobustnessTest(Home):
    def test_parallel_tool_calls_all_count(self):
        self.hook("UserPromptSubmit")
        with ThreadPoolExecutor(max_workers=12) as pool:
            list(pool.map(lambda i: self.hook("PostToolUse", "Read", f"p{i}"), range(24)))
        self.assertEqual(self.record()["calls"], 24)

    def test_a_pre_that_lands_after_its_post_is_not_left_running(self):
        self.hook("UserPromptSubmit")
        self.hook("PostToolUse", "Read", "late")
        self.hook("PreToolUse", "Read", "late")
        self.assertEqual(self.record()["in_flight"], {})

    def test_a_failed_tool_leaves_flight(self):
        self.hook("UserPromptSubmit")
        self.hook("PreToolUse", "Bash", "f1")
        self.hook("PostToolUseFailure", "Bash", "f1")
        rec = self.record()
        self.assertEqual(rec["in_flight"], {})
        self.assertEqual(rec["calls"], 1)

    def test_stop_clears_whatever_is_in_flight(self):
        self.hook("UserPromptSubmit")
        self.hook("PreToolUse", "Bash", "interrupted")
        self.hook("Stop")
        self.assertEqual(self.record()["in_flight"], {})

    def test_a_payload_too_big_to_read_whole_still_counts(self):
        raw = json.dumps({"session_id": "s1", "hook_event_name": "PostToolUse", "tool_name": "Read",
                          "tool_use_id": "big", "tool_response": "x" * (2 << 20)})
        self.hook(None, raw=raw)
        self.assertEqual(self.record()["calls"], 1)

    def test_garbage_and_empty_input_exit_quietly(self):
        for raw in ("", "not json", "[]", '{"hook_event_name": "PreToolUse"}'):
            self.hook(None, raw=raw)
        self.assertEqual([f for f in os.listdir(self.scripts) if f.startswith("work-activity")], [])

    def test_an_unreadable_record_starts_over(self):
        with open(self.record_path(), "w") as f:
            f.write("{broken")
        self.hook("PostToolUse", "Read", "r")
        self.assertEqual(self.record()["calls"], 1)

    def test_writes_stay_under_the_scripts_folder(self):
        self.hook("PostToolUse", "Read", "r", sid="../../escape")
        self.assertTrue(os.path.exists(os.path.join(self.scripts, "work-activity-escape.json")))
        self.assertEqual(sorted(os.listdir(os.path.join(self.home, ".claude"))), ["projects", "scripts"])


class PruneTest(Home):
    def test_records_of_ended_sessions_are_removed(self):
        self.hook("PostToolUse", "Read", "r", sid="ended")
        old = time.time() - 30 * 3600
        os.utime(self.record_path("ended"), (old, old))
        rec = self.record("ended")
        rec["transcript"] = None
        with open(self.record_path("ended"), "w") as f:
            json.dump(rec, f)
        os.utime(self.record_path("ended"), (old, old))
        self.hook("PostToolUse", "Read", "r", sid="live")
        code = (f"import sys; sys.path.insert(0, {BIN!r})\n"
                "import usage_common as u\nu.work_progress_prune()")
        subprocess.run([sys.executable, "-c", code], env=env_for(self.home), check=True, timeout=30)
        self.assertFalse(os.path.exists(self.record_path("ended")))
        self.assertTrue(os.path.exists(self.record_path("live")))


class SessionStartHintTest(Home):
    def context(self, env=None):
        r = subprocess.run([sys.executable, SESSION_HOOK], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, env=env_for(self.home, env), timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]

    def test_every_session_is_told_how_to_set_a_bar(self):
        ctx = self.context()
        self.assertIn('work-progress.py set "<task>" --steps "a,b,c" --eta 30m', ctx)
        self.assertIn("step <name>", ctx)
        self.assertIn("clear", ctx)
        hint = [p for p in ctx.split(" | ") if p.startswith("Work progress bar")]
        self.assertEqual(len(hint), 1)
        self.assertNotIn("\n", hint[0])

    def test_hint_zero_leaves_it_out(self):
        self.assertNotIn("work-progress.py", self.context({"CLAUDE_USAGE_PROGRESS_HINT": "0"}))


@unittest.skipUnless(os.path.exists("/bin/bash"), "install.sh needs bash")
class InstallTest(Home):
    def install(self):
        r = subprocess.run(["/bin/bash", INSTALL], input="Y\nN\n", capture_output=True, text=True,
                           env={"HOME": self.home, "PATH": "/usr/bin:/bin"}, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(self.home, ".claude", "settings.json")) as f:
            return json.load(f)

    @staticmethod
    def entries(settings, script):
        return [(event, group.get("matcher"), h)
                for event, groups in settings["hooks"].items() for group in groups
                for h in group.get("hooks", []) if script in h.get("command", "")]

    def test_install_wires_the_activity_hook_async_on_five_events(self):
        settings = self.install()
        found = self.entries(settings, "work-activity-hook.py")
        self.assertEqual(sorted(e for e, _, _ in found),
                         ["PostToolUse", "PostToolUseFailure", "PreToolUse", "Stop", "UserPromptSubmit"])
        for event, matcher, h in found:
            self.assertIs(h.get("async"), True, event)
            if "Tool" in event:
                self.assertEqual(matcher, "*")
        self.assertTrue(os.path.exists(os.path.join(self.scripts, "work-activity-hook.py")))

    def test_running_install_again_adds_no_duplicates(self):
        first = self.install()
        second = self.install()
        self.assertEqual({k: len(v) for k, v in first["hooks"].items()},
                         {k: len(v) for k, v in second["hooks"].items()})
        self.assertEqual(len(self.entries(second, "fable-agent-posttooluse-hook.py")), 1)

    def test_an_existing_install_gets_the_hooks_on_a_re_run(self):
        settings_path = os.path.join(self.home, ".claude", "settings.json")
        os.makedirs(os.path.dirname(settings_path), exist_ok=True)
        with open(settings_path, "w") as f:
            json.dump({"statusLine": {"type": "command",
                                      "command": "python3 ~/.claude/scripts/statusline.py",
                                      "refreshInterval": 2},
                       "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo mine"}]}]}}, f)
        settings = self.install()
        self.assertEqual(len(self.entries(settings, "work-activity-hook.py")), 5)
        self.assertEqual(settings["hooks"]["Stop"][0]["hooks"][0]["command"], "echo mine")


if __name__ == "__main__":
    unittest.main()

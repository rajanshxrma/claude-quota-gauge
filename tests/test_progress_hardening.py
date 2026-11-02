"""Tests for 0.27.0: every way the work progress row could vanish or break,
each reproduced and then held fixed, and the row of other sessions' bars.

Run with:  python3 -m unittest discover -s tests -v

Same isolation as the rest of the suite: each script runs against a
throwaway HOME with CLAUDE_USAGE_*, CLAUDE_CODE_SESSION_ID, NO_COLOR and
COLUMNS stripped from the inherited environment. Claude Code's registry of
running processes (~/.claude/sessions/<pid>.json) is written by the tests
inside that HOME, naming this test process, which is the parent of every
script it runs -- the same relation Claude Code has to the scripts it runs.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(REPO_ROOT, "bin")
PROGRESS = os.path.join(BIN, "work-progress.py")
STRIPPED = {"CLAUDE_CODE_SESSION_ID", "NO_COLOR", "CLICOLOR_FORCE", "COLUMNS"}
ANSI = re.compile("\x1b\\[[0-9;]*m")


def env_for(home, extra=None):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("CLAUDE_USAGE") and k not in STRIPPED}
    env.update({"HOME": home, "USERPROFILE": home, "PYTHONUTF8": "1", "COLUMNS": "200",
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "CLAUDE_USAGE_PROGRESS_LIVE": "0"})
    env.update(extra or {})
    return env


def width(text):
    """Terminal columns, wide characters counted double."""
    import unicodedata
    plain = ANSI.sub("", text)
    return sum(0 if unicodedata.combining(c) else
               2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in plain)


class Home(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = self._tmp.name
        self.scripts = os.path.join(self.home, ".claude", "scripts")
        self.sessions = os.path.join(self.home, ".claude", "sessions")
        self.projects = os.path.join(self.home, ".claude", "projects", "-proj")
        os.makedirs(self.scripts)
        os.makedirs(self.projects)
        self.now = time.time()

    def tearDown(self):
        self._tmp.cleanup()

    # -- helpers ---------------------------------------------------------
    def wp(self, *args, session="s1", env=None):
        argv = list(args) + (["--session", session] if session else [])
        return subprocess.run([sys.executable, PROGRESS] + argv, capture_output=True, text=True,
                              encoding="utf-8", env=env_for(self.home, env), cwd=self.home,
                              timeout=30)

    def py(self, body, env=None):
        """Runs `body` with usage_common imported as `u`, in this HOME."""
        code = (f"import sys; sys.path.insert(0, {BIN!r})\n"
                "import usage_common as u\n"
                "from datetime import datetime, timezone\n"
                "now = datetime.now(timezone.utc)\n" + body)
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                           encoding="utf-8", env=env_for(self.home, env), timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def path(self, sid):
        return os.path.join(self.scripts, f"work-progress-{sid}.json")

    def write_bar(self, sid, label="release", ago_updated=60, ago_started=3600, **fields):
        state = {"session": sid, "label": label, "steps": ["a", "b", "c", "d"],
                 "finished": {}, "started_at": self.now - ago_started,
                 "updated_at": self.now - ago_updated}
        state.update(fields)
        with open(self.path(sid), "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
        t = self.now - ago_updated
        os.utime(self.path(sid), (t, t))
        return state

    def transcript(self, sid, ago):
        path = os.path.join(self.projects, f"{sid}.jsonl")
        with open(path, "w") as f:
            f.write("{}\n")
        t = self.now - ago
        os.utime(path, (t, t))
        return path

    def register(self, sid, pid=None):
        """Claude Code's registry entry for a running process."""
        os.makedirs(self.sessions, exist_ok=True)
        pid = os.getpid() if pid is None else pid
        with open(os.path.join(self.sessions, f"{pid}.json"), "w") as f:
            json.dump({"pid": pid, "sessionId": sid}, f)
        return pid

    def row(self, sid="s1", transcript=None, claude_pid=None, env=None):
        return self.py(f"print(u.work_progress_line({sid!r}, now, {transcript!r}, {claude_pid!r}))",
                       dict({"NO_COLOR": "1"}, **(env or {}))).rstrip("\n")

    def rows(self, sid="s1", transcript=None, env=None):
        out = self.py(f"print(json.dumps(u.work_progress_rows({sid!r}, now, {transcript!r})))"
                      .replace("print(", "import json; print(", 1),
                      dict({"NO_COLOR": "1"}, **(env or {})))
        return json.loads(out)


class SessionIdTest(Home):
    """Failure 1: a shell without CLAUDE_CODE_SESSION_ID could not set a bar."""

    def test_a_shell_without_the_variable_finds_its_session_in_the_registry(self):
        self.register("from-registry")
        r = self.wp("set", "x", "--steps", "a,b", session=None)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(self.path("from-registry")))
        with open(self.path("from-registry")) as f:
            self.assertEqual(json.load(f)["claude_pid"], os.getpid())

    def test_without_a_registry_it_is_still_a_clear_usage_error(self):
        r = self.wp("set", "x", session=None)
        self.assertEqual(r.returncode, 2)
        self.assertIn("no session id", r.stderr)


class SessionIdChangedTest(Home):
    """Failure 2: the session id a process runs under changes (a cleared or
    resumed conversation) and the bar, keyed by the old id, disappeared."""

    def setUp(self):
        super().setUp()
        self.pid = self.register("new-id")
        self.write_bar("old-id", label="carried over", claude_pid=self.pid)

    def test_the_row_follows_the_process(self):
        row = self.row("new-id", claude_pid=self.pid)
        self.assertIn("carried over", row)
        self.assertIn("0/4 ▸ a", row)

    def test_not_for_a_different_process(self):
        self.assertEqual(self.row("new-id", claude_pid=self.pid + 1), "")

    def test_the_commands_adopt_the_bar_under_the_new_id(self):
        r = self.wp("step", session="new-id")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(self.path("old-id")))
        with open(self.path("new-id")) as f:
            state = json.load(f)
        self.assertEqual((state["session"], list(state["finished"])), ("new-id", ["a"]))

    def test_naming_another_session_never_moves_this_ones_bar(self):
        r = self.wp("set", "theirs", session="someone-else")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(self.path("old-id")))
        with open(self.path("someone-else")) as f:
            self.assertNotIn("claude_pid", json.load(f))

    def test_it_is_not_listed_twice(self):
        rows = self.py("import json\nprint(json.dumps(u.work_progress_rows('new-id', now, None, "
                       f"{self.pid})))", {"NO_COLOR": "1"})
        rows = json.loads(rows)
        self.assertEqual(len(rows), 1, rows)


class AtomicWriteTest(Home):
    """Failure 3 (checked, not found): a redraw racing a write. Writes go
    through a temporary file and a rename, so a reader never sees half a
    file; this holds it."""

    def test_a_redraw_during_writes_always_draws_the_bar(self):
        self.wp("set", "racing", "--steps", "a,b,c,d", "--eta", "1h")
        writer = subprocess.Popen(
            [sys.executable, "-c",
             f"import subprocess, sys\nfor i in range(25):\n"
             f"    subprocess.run([sys.executable, {PROGRESS!r}, 'note', 'n' * (i % 7 + 1) * 40, "
             f"'--session', 's1'])"],
            env=env_for(self.home), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        out = self.py("import time\nbad = 0\nn = 0\nend = time.time() + 2.5\n"
                      "while time.time() < end:\n"
                      "    line = u.work_progress_line('s1', now)\n"
                      "    n += 1\n"
                      "    if 'racing' not in line or line.startswith('progress:'): bad += 1\n"
                      "print(n, bad)", {"NO_COLOR": "1"})
        writer.wait(timeout=60)
        n, bad = map(int, out.split())
        self.assertGreater(n, 50)
        self.assertEqual(bad, 0)


class QuietAndStaleTest(Home):
    """Failure 4: a bar untouched for 8 hours vanished even while its
    session was still working. 0.30.0 bounds that: a bar nobody touches
    expires after CLAUDE_USAGE_PROGRESS_EXPIRE_HOURS (3) even in a busy
    session, so with the bound raised the old guarantee still holds."""

    def test_a_working_session_keeps_its_bar_with_the_quiet_mark(self):
        self.write_bar("s1", ago_updated=9 * 3600, ago_started=10 * 3600)
        tp = self.transcript("s1", ago=30)
        row = self.row("s1", transcript=tp, env={"CLAUDE_USAGE_PROGRESS_EXPIRE_HOURS": "12"})
        self.assertIn("release", row)
        self.assertIn("⚠ quiet 9h", row)

    def test_a_working_session_no_longer_keeps_an_expired_bar(self):
        self.write_bar("s1", ago_updated=9 * 3600, ago_started=10 * 3600)
        tp = self.transcript("s1", ago=30)
        self.assertNotIn("release", self.row("s1", transcript=tp))

    def test_a_session_gone_quiet_too_still_hides_it(self):
        self.write_bar("s1", ago_updated=9 * 3600, ago_started=10 * 3600)
        tp = self.transcript("s1", ago=5 * 3600)
        self.assertEqual(self.row("s1", transcript=tp), "")


class ErrorsAreSeenTest(Home):
    """Failure 5: any exception in the row was swallowed and the row simply
    vanished. Now it says why."""

    def test_an_exception_shows_a_short_reason(self):
        self.write_bar("s1")
        out = self.py("def boom(*a, **k):\n    raise RuntimeError('x')\n"
                      "u.work_progress_view = boom\n"
                      "print(u.work_progress_line('s1', now))", {"NO_COLOR": "1"})
        self.assertEqual(out.strip(), "progress: couldn't draw the bar (RuntimeError)")

    def test_a_broken_other_sessions_scan_leaves_this_row_alone(self):
        self.write_bar("s1")
        out = self.py("def boom(*a, **k):\n    raise OSError('x')\n"
                      "u.work_progress_others = boom\n"
                      "import json\nprint(json.dumps(u.work_progress_rows('s1', now)))",
                      {"NO_COLOR": "1"})
        rows = json.loads(out)
        self.assertIn("release", rows[0])
        self.assertTrue(rows[1].startswith("progress: couldn't read the other sessions"))

    def test_an_unreadable_bar_says_so(self):
        with open(self.path("s1"), "w") as f:
            f.write("{half a fi")
        self.assertTrue(self.row().startswith("progress: this session's bar can't be read"))

    def test_no_bar_at_all_is_still_no_row(self):
        self.assertEqual(self.row(), "")


class WidthTest(Home):
    """Failure 6: the label, the step name and the bar never shrank, and
    wide characters were counted as one column, so on a narrow terminal or
    with a long or Japanese label the row was wider than the terminal and
    wrapped."""

    LABELS = ["release 2.4.0 (17) with a very long name indeed", "日本語のリリース作業 第二段階",
              "🚀 launch 🚀 launch 🚀 launch", "x"]

    def test_the_row_always_fits(self):
        for label in self.LABELS:
            self.write_bar("s1", label=label, eta_at=self.now + 3600, note="a note " * 20,
                           steps=["build and gates and everything else too", "b", "c", "d"])
            for columns in (24, 30, 40, 50, 66, 80, 120):
                for ascii_only in ("0", "1"):
                    row = self.row(env={"COLUMNS": str(columns),
                                        "CLAUDE_USAGE_PROGRESS_ASCII": ascii_only,
                                        "CLAUDE_USAGE_PROGRESS_LIVE": "1"})
                    self.assertLessEqual(width(row), columns - 4, (label, columns, row))
                    self.assertNotIn("\n", row)

    def test_a_wide_terminal_keeps_everything(self):
        self.write_bar("s1", label="日本語のリリース", eta_at=self.now + 3600)
        row = self.row(env={"COLUMNS": "200"})
        self.assertIn("日本語のリリース", row)
        self.assertIn("0/4 ▸ a", row)


class PastEtaTest(Home):
    """Failure 7 (checked, holds): an estimate whose time has passed."""

    def test_no_pace_yet_reads_past_estimate(self):
        self.write_bar("s1", eta_at=self.now - 600)
        row = self.row()
        self.assertIn("past estimate", row)
        self.assertNotIn("-", ANSI.sub("", row).split("in ·")[-1])

    def test_with_a_pace_the_pace_takes_over(self):
        self.write_bar("s1", eta_at=self.now - 600, finished={"a": self.now - 1800},
                       last_done_at=self.now - 1800)
        self.assertRegex(self.row(), r"~\d+[hm][\dhm ]* left")


class NamesTest(Home):
    """Failure 8: a step name could not contain a comma, and a newline or an
    escape code in a label, step or note broke the row; a terminal that
    could not encode a character lost the whole status line."""

    def test_step_names_with_commas_and_unicode(self):
        r = self.wp("set", "x", "--step", "build, then sign", "--step", "tést ✓", "--step", "ship")
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.path("s1"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["steps"], ["build, then sign", "tést ✓", "ship"])
        self.assertEqual(self.wp("step", "build, then sign").returncode, 0)
        self.assertIn("1/3 ▸ tést ✓", self.row())

    def test_control_characters_never_reach_the_terminal(self):
        self.write_bar("s1", label="bad\nlabel\x1b[31m red", note="line one\nline two\x07",
                       steps=["st\tep\x1b]0;title\x07", "b"])
        row = self.row()
        self.assertNotIn("\n", row)
        self.assertNotIn("\x1b", row)
        self.assertNotIn("\x07", row)
        self.assertIn("bad label red", row)

    def test_a_terminal_that_cannot_encode_the_row_still_gets_a_status_line(self):
        app = os.path.join(self.home, "app")
        os.makedirs(app)
        for name in ("statusline.py", "usage_common.py"):
            shutil.copy2(os.path.join(BIN, name), app)
        with open(os.path.join(app, "usage-statusline.py"), "w") as f:
            f.write("import sys\ndef main():\n    sys.stdin.read()\n    print('quota line')\n")
        with open(os.path.join(app, "workload-gauge.py"), "w") as f:
            f.write("print('workload line')\n")
        self.write_bar("s1", label="日本語 ✓")
        env = env_for(self.home, {"PYTHONIOENCODING": "ascii", "PYTHONUTF8": "0",
                                  "CLAUDE_USAGE_PROGRESS_ASCII": "0"})
        r = subprocess.run([sys.executable, os.path.join(app, "statusline.py")],
                           input=json.dumps({"session_id": "s1"}).encode(), capture_output=True,
                           env=env, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(b"quota line", r.stdout)
        self.assertEqual(len(r.stdout.split(b"\n")), 3)


@unittest.skipIf(sys.platform == "win32", "advisory locks")
class ConcurrentCommandsTest(Home):
    """Failure 9 (checked, holds): many sessions writing at once."""

    def test_many_sessions_setting_and_stepping_at_once(self):
        env = env_for(self.home)
        procs = []
        for i in range(6):
            procs.append(subprocess.Popen(
                [sys.executable, "-c",
                 f"import subprocess, sys\n"
                 f"subprocess.run([sys.executable, {PROGRESS!r}, 'set', 'w{i}', '--steps', 'a,b,c', "
                 f"'--session', 'p{i}'])\n"
                 f"for s in 'abc': subprocess.run([sys.executable, {PROGRESS!r}, 'step', s, "
                 f"'--session', 'p{i}'])"],
                env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        for p in procs:
            p.wait(timeout=120)
        for i in range(6):
            with open(self.path(f"p{i}")) as f:
                self.assertEqual(len(json.load(f)["finished"]), 3, i)


class PruneTest(Home):
    """Failure 10: bars of sessions that had ended stayed on disk for a week."""

    def test_ended_sessions_go_running_and_recent_ones_stay(self):
        self.register("running")  # this test process stands in for Claude Code
        self.write_bar("running", ago_updated=30 * 3600, ago_started=31 * 3600)
        self.write_bar("ended", ago_updated=3 * 3600, ago_started=4 * 3600)
        self.write_bar("recent", ago_updated=3600)
        self.write_bar("working", ago_updated=5 * 3600, ago_started=6 * 3600,
                       transcript=self.transcript("working", ago=60))
        with open(os.path.join(self.scripts, ".work-progress-ended.pulse"), "w") as f:
            f.write("1")
        self.wp("set", "mine", "--steps", "a,b")
        left = sorted(os.listdir(self.scripts))
        self.assertNotIn("work-progress-ended.json", left)
        for sid in ("running", "recent", "working", "s1"):
            self.assertIn(f"work-progress-{sid}.json", left)

    def test_without_a_registry_a_day_untouched_is_ended(self):
        self.write_bar("hours", ago_updated=5 * 3600, ago_started=6 * 3600)
        self.write_bar("days", ago_updated=30 * 3600, ago_started=31 * 3600)
        self.wp("set", "mine")
        self.assertTrue(os.path.exists(self.path("hours")))
        self.assertFalse(os.path.exists(self.path("days")))

    def test_the_session_start_hook_cleans_up_too(self):
        os.makedirs(self.sessions)
        self.write_bar("ended", ago_updated=3 * 3600, ago_started=4 * 3600)
        r = subprocess.run([sys.executable, os.path.join(BIN, "usage-session-hook.py")],
                           input="{}", capture_output=True, text=True,
                           env=env_for(self.home), timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(self.path("ended")))


class OtherSessionsTest(Home):
    """0.27.0: the bars other live sessions have up, on one compact row."""

    def test_none_means_no_row(self):
        self.assertEqual(self.rows(), [])
        self.write_bar("s1")
        self.assertEqual(len(self.rows()), 1)

    def test_compact_newest_first_at_most_three(self):
        for i, ago in enumerate((600, 60, 1200, 300)):
            self.write_bar(f"o{i}", label=f"task {i}", ago_updated=ago, eta_at=self.now + 1800,
                           finished={"a": self.now - ago}, last_done_at=self.now - ago)
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertTrue(row.startswith("other sessions  "), row)
        names = re.findall(r"task \d", row)
        self.assertEqual(names, ["task 1", "task 3", "task 0"])  # newest first, three
        self.assertRegex(row, r"task 1 · 25% · ~\d+[hm]")

    def test_this_sessions_bar_is_not_repeated(self):
        self.write_bar("s1", label="mine")
        self.write_bar("o1", label="theirs")
        rows = self.rows()
        self.assertEqual(len(rows), 2)
        self.assertIn("mine", rows[0])
        self.assertNotIn("mine", rows[1])
        self.assertIn("theirs", rows[1])

    def test_live_means_touched_or_written_in_the_last_two_hours(self):
        self.write_bar("old", label="old bar", ago_updated=3 * 3600, ago_started=4 * 3600)
        self.write_bar("busy", label="busy bar", ago_updated=150 * 60, ago_started=4 * 3600,
                       transcript=self.transcript("busy", ago=120))
        row = self.rows()[0]
        self.assertIn("busy bar", row)
        self.assertNotIn("old bar", row)

    def test_a_bar_finished_long_ago_stays_hidden_and_a_fresh_one_says_done(self):
        steps = {"a": self.now - 900, "b": self.now - 600, "c": self.now - 300, "d": self.now - 120}
        self.write_bar("fresh", label="fresh", finished=steps, finished_at=self.now - 120)
        long_ago = {k: v - 3600 for k, v in steps.items()}
        self.write_bar("gone", label="gone", finished=long_ago, finished_at=self.now - 3720,
                       ago_updated=3720)
        row = self.rows()[0]
        self.assertIn("fresh · 100% · ✓ done", row)
        self.assertNotIn("gone", row)

    def test_it_fits_the_terminal(self):
        for i in range(3):
            self.write_bar(f"o{i}", label=f"a fairly long task label number {i}",
                           eta_at=self.now + 7200)
        for columns in (30, 50, 80, 120):
            row = self.rows(env={"COLUMNS": str(columns)})[0]
            self.assertLessEqual(width(row), columns - 4, (columns, row))

    def test_switched_off(self):
        self.write_bar("o1")
        self.assertEqual(self.rows(env={"CLAUDE_USAGE_PROGRESS_OTHERS": "0"}), [])

    def test_ascii(self):
        self.write_bar("o1", eta_at=self.now + 1800)
        row = self.rows(env={"CLAUDE_USAGE_PROGRESS_ASCII": "1"})[0]
        self.assertTrue(row.isascii(), row)


if __name__ == "__main__":
    unittest.main(verbosity=2)

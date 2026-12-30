"""Tests for 0.30.0: the work row keeps itself current.

A bar used to stay up for as long as its session kept working, so a session
that forgot its `clear` showed the previous job's label all the next day.
These tests hold the fix: a bar nobody touches expires (3 hours, or twice
its estimate and never under 30 minutes), a bar whose session no running
Claude Code holds leaves the other sessions' row, and with no bar showing
the row names the current work from live signals (the newest commit of the
session's repo, then a long job the gauge knows of, then the activity row),
marked with "◌" so it is never taken for a bar a session set. Nothing keeps
a label between redraws, so a set, a step, a clear, an expiry or a new
commit shows on the very next one.

Run with:  python3 -m unittest discover -s tests -v

Same isolation as the rest of the suite: every script runs against a
throwaway HOME with CLAUDE_USAGE_*, CLAUDE_CODE_SESSION_ID, NO_COLOR and
COLUMNS stripped from the inherited environment. The repos are throwaway
git repos inside that HOME, committed to with hooks off.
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
from datetime import datetime, timezone

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(REPO_ROOT, "bin")
PROGRESS = os.path.join(BIN, "work-progress.py")
HOOK = os.path.join(BIN, "work-activity-hook.py")
STATUSLINE = os.path.join(BIN, "statusline.py")
STRIPPED = {"CLAUDE_CODE_SESSION_ID", "NO_COLOR", "CLICOLOR_FORCE", "COLUMNS"}
ANSI = re.compile("\x1b\\[[0-9;]*m")
HAS_GIT = shutil.which("git") is not None


def env_for(home, extra=None):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("CLAUDE_USAGE") and not k.startswith("GIT_") and k not in STRIPPED}
    env.update({"HOME": home, "USERPROFILE": home, "PYTHONUTF8": "1", "COLUMNS": "200",
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "XDG_CONFIG_HOME": home,
                "CLAUDE_USAGE_PROGRESS_LIVE": "0",
                "CLAUDE_USAGE_OAUTH_PULL": "0"})  # no network, no keychain
    env.update(extra or {})
    return env


class Home(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = os.path.realpath(self._tmp.name)
        self.scripts = os.path.join(self.home, ".claude", "scripts")
        self.projects = os.path.join(self.home, ".claude", "projects", "-proj")
        self.sessions = os.path.join(self.home, ".claude", "sessions")
        os.makedirs(self.scripts)
        os.makedirs(self.projects)
        self.transcript = os.path.join(self.projects, "s1.jsonl")
        with open(self.transcript, "w") as f:
            f.write("{}\n")
        self.now = time.time()

    def tearDown(self):
        self._tmp.cleanup()

    # -- helpers ---------------------------------------------------------
    def wp(self, *args, sid="s1", env=None):
        r = subprocess.run([sys.executable, PROGRESS] + list(args) + ["--session", sid],
                           capture_output=True, text=True, encoding="utf-8",
                           env=env_for(self.home, env), cwd=self.home, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def row(self, sid="s1", cwd=None, env=None):
        code = (f"import sys; sys.path.insert(0, {BIN!r})\n"
                "import usage_common as u\n"
                "from datetime import datetime, timezone\n"
                f"print(u.work_progress_line({sid!r}, datetime.now(timezone.utc), "
                f"{self.transcript!r}, None, cwd={cwd!r}))")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                           encoding="utf-8", env=env_for(self.home, dict({"NO_COLOR": "1"}, **(env or {}))),
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.rstrip("\n")

    def rows(self, sid="s1", env=None):
        code = (f"import sys, json; sys.path.insert(0, {BIN!r})\n"
                "import usage_common as u\n"
                "from datetime import datetime, timezone\n"
                f"print(json.dumps(u.work_progress_rows({sid!r}, datetime.now(timezone.utc), "
                f"{self.transcript!r})))")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                           encoding="utf-8", env=env_for(self.home, dict({"NO_COLOR": "1"}, **(env or {}))),
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def bar_path(self, sid="s1"):
        return os.path.join(self.scripts, f"work-progress-{sid}.json")

    def write_bar(self, sid="s1", label="release 113", ago_updated=60, ago_started=None, **fields):
        state = {"session": sid, "label": label, "steps": ["build", "ship"], "finished": {},
                 "started_at": self.now - (ago_started if ago_started is not None else ago_updated + 60),
                 "updated_at": self.now - ago_updated}
        state.update(fields)
        with open(self.bar_path(sid), "w", encoding="utf-8") as f:
            json.dump(state, f)

    def busy_transcript(self):
        """The session is still writing: the 0.27.0 rule kept its bar up."""
        os.utime(self.transcript, (self.now, self.now))

    def git(self, repo, *args, env=None):
        r = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-C", repo] + list(args),
                           capture_output=True, text=True, env=env_for(self.home, env), timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def repo(self, name="appdir", subject="added the voice room", ago=120):
        path = os.path.join(self.home, name)
        os.makedirs(path)
        self.git(path, "init", "-q")
        self.commit(path, subject, ago)
        return path

    def commit(self, repo, subject, ago=0):
        stamp = f"@{int(self.now - ago)} +0000"
        with open(os.path.join(repo, "f.txt"), "a") as f:
            f.write(subject + "\n")
        self.git(repo, "add", "f.txt")
        self.git(repo, "commit", "-q", "-m", subject,
                 env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                      "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
                      "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp})

    def hook(self, event, tool=None, use_id=None, tool_input=None, sid="s1", cwd=None):
        payload = {"session_id": sid, "transcript_path": self.transcript, "hook_event_name": event,
                   "tool_name": tool, "tool_use_id": use_id, "tool_input": tool_input or {},
                   "cwd": cwd or self.home}
        r = subprocess.run([sys.executable, HOOK], input=json.dumps(payload), capture_output=True,
                           text=True, encoding="utf-8", env=env_for(self.home), timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)


class ExpiryTest(Home):
    """A stale bar is hidden, however busy its session is."""

    def test_a_stale_bar_is_hidden(self):
        self.write_bar(ago_updated=3 * 3600 + 120)
        self.busy_transcript()
        self.assertNotIn("release 113", self.row())

    def test_a_live_bar_shows(self):
        self.write_bar(ago_updated=3 * 3600 - 300)
        self.busy_transcript()
        self.assertTrue(self.row().startswith("release 113"), self.row())
        self.wp("set", "release 114", "--steps", "walk,ship")
        self.assertTrue(self.row().startswith("release 114"), self.row())

    def test_a_bar_with_an_estimate_expires_at_twice_it(self):
        # a 10 minute estimate, untouched 31 minutes: past the 30 minute floor
        self.write_bar(ago_updated=31 * 60, eta_at=self.now - 21 * 60, eta_set_at=self.now - 31 * 60)
        self.busy_transcript()
        self.assertEqual(self.row(), "")
        # a 5 minute estimate, untouched 20 minutes: inside the 30 minute floor
        self.write_bar(ago_updated=20 * 60, eta_at=self.now - 15 * 60, eta_set_at=self.now - 20 * 60)
        self.assertTrue(self.row().startswith("release 113"))
        # a 2 hour estimate, untouched 3.5 hours: inside twice it, so past the plain 3 hours
        self.write_bar(ago_updated=210 * 60, eta_at=self.now - 90 * 60, eta_set_at=self.now - 210 * 60)
        self.assertTrue(self.row().startswith("release 113"))
        self.write_bar(ago_updated=250 * 60, eta_at=self.now - 130 * 60, eta_set_at=self.now - 250 * 60)
        self.assertEqual(self.row(), "")

    def test_the_bound_comes_from_the_environment_and_zero_turns_it_off(self):
        self.write_bar(ago_updated=4 * 3600)
        self.busy_transcript()
        self.assertEqual(self.row(), "")
        self.assertTrue(self.row(env={"CLAUDE_USAGE_PROGRESS_EXPIRE_HOURS": "5"}).startswith("release"))
        self.assertTrue(self.row(env={"CLAUDE_USAGE_PROGRESS_EXPIRE_HOURS": "0"}).startswith("release"))

    def test_status_says_it_expired_and_a_step_brings_it_back_at_once(self):
        self.write_bar(ago_updated=4 * 3600)
        self.busy_transcript()
        out = self.wp("status").stdout
        self.assertIn("no, expired: untouched for 4h", out)
        view = json.loads(self.wp("status", "--json").stdout)
        self.assertEqual((view["visible"], view["hidden_reason"]), (False, "expired"))
        self.wp("step", "build")
        self.assertTrue(self.row().startswith("release 113"), self.row())

    def test_eta_records_when_it_was_given(self):
        self.wp("set", "job", "--steps", "a,b", "--eta", "10m")
        with open(self.bar_path()) as f:
            raw = json.load(f)
        self.assertAlmostEqual(raw["eta_set_at"], time.time(), delta=30)
        self.assertAlmostEqual(raw["eta_at"] - raw["eta_set_at"], 600, delta=1)
        view = json.loads(self.wp("status", "--json").stdout)
        self.assertEqual(view["expire_after_s"], 1800)  # twice 10m is under the 30m floor
        self.wp("eta", "2h")
        self.assertEqual(json.loads(self.wp("status", "--json").stdout)["expire_after_s"], 4 * 3600)
        self.wp("eta", "off")
        self.assertEqual(json.loads(self.wp("status", "--json").stdout)["expire_after_s"], 3 * 3600)

    def test_a_finished_bar_keeps_its_own_rule(self):
        self.write_bar(ago_updated=600, finished={"build": self.now - 900, "ship": self.now - 600})
        self.assertIn("done", self.row())


class EndedSessionTest(Home):
    """A bar whose session no running Claude Code holds leaves the other
    sessions' row."""

    def register(self, sid, pid=None):
        os.makedirs(self.sessions, exist_ok=True)
        pid = pid or os.getpid()
        with open(os.path.join(self.sessions, f"{pid}.json"), "w") as f:
            json.dump({"pid": pid, "sessionId": sid}, f)

    def test_an_ended_sessions_bar_leaves_the_other_sessions_row(self):
        self.write_bar(sid="other", label="other job", ago_updated=120)
        self.register("s1")  # only this session is running
        self.assertFalse(any("other job" in r for r in self.rows()), self.rows())

    def test_a_running_sessions_bar_stays(self):
        self.write_bar(sid="other", label="other job", ago_updated=120)
        self.register("other")
        self.assertTrue(any("other job" in r for r in self.rows()), self.rows())

    def test_without_a_registry_nothing_is_called_ended(self):
        self.write_bar(sid="other", label="other job", ago_updated=120)
        self.assertTrue(any("other job" in r for r in self.rows()), self.rows())

    def test_an_expired_bar_leaves_the_other_sessions_row(self):
        self.write_bar(sid="other", label="other job", ago_updated=3 * 3600 + 60)
        os.utime(self.transcript, (self.now, self.now))
        self.write_bar(sid="other", label="other job", ago_updated=3 * 3600 + 60,
                       transcript=self.transcript)
        self.assertFalse(any("other job" in r for r in self.rows()), self.rows())


@unittest.skipUnless(HAS_GIT, "git is not installed")
class DerivedLabelTest(Home):
    """A derived label appears with no bar."""

    def test_a_derived_label_appears_with_no_bar(self):
        repo = self.repo(subject="added the voice room", ago=300)
        row = self.row(cwd=repo)
        self.assertTrue(row.startswith("◌ appdir · added the voice room · 5m ago"), row)

    def test_from_a_subfolder_too(self):
        repo = self.repo()
        os.makedirs(os.path.join(repo, "src", "deep"))
        self.assertIn("added the voice room", self.row(cwd=os.path.join(repo, "src", "deep")))

    def test_a_commit_older_than_two_hours_is_not_the_current_work(self):
        repo = self.repo(ago=2 * 3600 + 60)
        self.assertEqual(self.row(cwd=repo), "")
        env = {"CLAUDE_USAGE_PROGRESS_COMMIT_HOURS": "3"}
        self.assertIn("added the voice room", self.row(cwd=repo, env=env))

    def test_an_expired_bar_gives_way_to_the_derived_label(self):
        repo = self.repo(subject="shipped 114")
        self.write_bar(label="release 113", ago_updated=5 * 3600)
        self.busy_transcript()
        row = self.row(cwd=repo)
        self.assertNotIn("release 113", row)
        self.assertTrue(row.startswith("◌ appdir · shipped 114"), row)

    def test_a_new_commit_shows_on_the_next_redraw(self):
        repo = self.repo(subject="first")
        self.assertIn("first", self.row(cwd=repo))
        self.commit(repo, "second")
        row = self.row(cwd=repo)
        self.assertIn("second", row)
        self.assertNotIn("first", row)

    def test_the_repo_the_session_worked_in_comes_from_the_activity_hook(self):
        repo = self.repo(subject="fixed the launch crash")
        self.hook("UserPromptSubmit")
        self.hook("PreToolUse", "Bash", "b1", {"command": f"cd {repo} && git status"})
        self.hook("PostToolUse", "Bash", "b1", {"command": f"cd {repo} && git status"})
        with open(os.path.join(self.scripts, "work-activity-s1.json")) as f:
            self.assertEqual(json.load(f)["repo"], repo)
        self.assertIn("fixed the launch crash", self.row(cwd=self.home))

    def test_an_edit_records_its_repo_and_a_read_does_not(self):
        repo = self.repo()
        self.hook("PostToolUse", "Read", "r1", {"file_path": os.path.join(repo, "f.txt")})
        with open(os.path.join(self.scripts, "work-activity-s1.json")) as f:
            self.assertNotIn("repo", json.load(f))
        self.hook("PostToolUse", "Edit", "e1", {"file_path": os.path.join(repo, "f.txt")})
        with open(os.path.join(self.scripts, "work-activity-s1.json")) as f:
            self.assertEqual(json.load(f)["repo"], repo)

    def test_the_activity_row_follows_the_derived_label(self):
        repo = self.repo(subject="measured the landing")
        self.hook("UserPromptSubmit")
        for i in range(3):
            self.hook("PreToolUse", "Bash", f"i{i}", {"command": f"cd {repo}"})
            self.hook("PostToolUse", "Bash", f"i{i}", {"command": f"cd {repo}"})
        path = os.path.join(self.scripts, "work-activity-s1.json")
        with open(path) as f:
            rec = json.load(f)
        rec["started_at"] -= 300
        with open(path, "w") as f:
            json.dump(rec, f)
        row = self.row()
        self.assertTrue(row.startswith("◌ appdir · measured the landing"), row)
        self.assertIn("working · 5m in · 3 calls · last Bash", row)

    def test_derived_zero_turns_the_label_off(self):
        repo = self.repo()
        self.assertEqual(self.row(cwd=repo, env={"CLAUDE_USAGE_PROGRESS_DERIVED": "0"}), "")

    def test_ascii_glyph(self):
        repo = self.repo()
        row = self.row(cwd=repo, env={"CLAUDE_USAGE_PROGRESS_ASCII": "1"})
        self.assertTrue(row.startswith("~ appdir | added the voice room"), row)

    def test_narrow_terminal_never_wraps(self):
        repo = self.repo(subject="a long subject " * 10)
        row = self.row(cwd=repo, env={"COLUMNS": "50"})
        self.assertLessEqual(len(row), 46, row)
        self.assertTrue(row.startswith("◌ appdir"), row)

    def test_not_a_repo_is_no_label(self):
        self.assertEqual(self.row(cwd=self.home), "")

    def test_the_statusline_reads_the_payloads_working_directory(self):
        repo = self.repo(subject="sealed build 114")
        payload = json.dumps({"session_id": "s1", "transcript_path": self.transcript,
                              "workspace": {"current_dir": repo}, "cwd": self.home,
                              "model": {"id": "claude-opus-5-5", "display_name": "Opus 5.5"},
                              "rate_limits": {"five_hour": {"used_percentage": 12, "resets_at": 1893456000},
                                              "seven_day": {"used_percentage": 30, "resets_at": 1893456000}}})
        r = subprocess.run([sys.executable, STATUSLINE], input=payload, capture_output=True, text=True,
                           encoding="utf-8", env=env_for(self.home, {"NO_COLOR": "1"}), timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = ANSI.sub("", r.stdout).split("\n")
        self.assertTrue(lines[-1].startswith("◌ appdir · sealed build 114"), lines)


class JobLabelTest(Home):
    def uc(self, sid, minutes_ago=12, active=True):
        since = datetime.fromtimestamp(self.now - minutes_ago * 60, timezone.utc).isoformat()
        with open(os.path.join(self.scripts, "ultracode-state.json"), "w") as f:
            json.dump({"active": active, "since": since, "reason": "audit of build 114",
                       "session_id": sid}, f)

    def test_this_sessions_long_job_is_the_derived_label(self):
        self.uc("s1")
        self.assertTrue(self.row().startswith("◌ ultracode · audit of build 114 · 12m in"), self.row())

    def test_another_sessions_job_or_a_finished_one_is_not(self):
        self.uc("someone-else")
        self.assertEqual(self.row(), "")
        self.uc("s1", active=False)
        self.assertEqual(self.row(), "")

    @unittest.skipUnless(HAS_GIT, "git is not installed")
    def test_a_fresh_commit_comes_before_the_job(self):
        self.uc("s1")
        repo = self.repo(subject="added the audit notes")
        self.assertIn("added the audit notes", self.row(cwd=repo))


@unittest.skipUnless(HAS_GIT, "git is not installed")
class AtOnceTest(Home):
    """The clear invalidates at once: nothing keeps a label between redraws."""

    def test_the_clear_invalidates_at_once(self):
        repo = self.repo(subject="sealed the ship chain")
        self.wp("set", "Cobux 113 ship", "--steps", "walk,archive,upload")
        self.assertTrue(self.row(cwd=repo).startswith("Cobux 113 ship"), self.row(cwd=repo))
        self.wp("clear")
        row = self.row(cwd=repo)
        self.assertTrue(row.startswith("◌ appdir · sealed the ship chain"), row)

    def test_a_set_replaces_the_derived_label_at_once(self):
        repo = self.repo()
        self.assertTrue(self.row(cwd=repo).startswith("◌"))
        self.wp("set", "release 115", "--steps", "a,b")
        self.assertTrue(self.row(cwd=repo).startswith("release 115"))

    def test_the_only_cache_is_keyed_by_commit_hash(self):
        repo = self.repo(subject="first")
        self.row(cwd=repo)
        with open(os.path.join(self.scripts, "work-derived-commits.json")) as f:
            cache = json.load(f)
        head = self.git(repo, "rev-parse", "HEAD").strip()
        self.assertEqual(cache[repo]["sha"], head)
        # a cache naming another commit is never shown: HEAD is read every redraw
        cache[repo]["subject"] = "stale words"
        cache[repo]["sha"] = "0" * 40
        with open(os.path.join(self.scripts, "work-derived-commits.json"), "w") as f:
            json.dump(cache, f)
        self.assertIn("first", self.row(cwd=repo))
        self.assertNotIn("stale words", self.row(cwd=repo))


if __name__ == "__main__":
    unittest.main()

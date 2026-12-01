"""Tests for the free limit resets (0.33.0): the `⟲N` status-line token, the
one-line summary (`usage-calibrate-fable.py --show-resets`), the `--json`
field, and the `--reset` / `--no-resets` arguments that record them.

Run with:  python3 -m unittest discover -s tests -v

Every script runs as a subprocess against an isolated HOME (never the real
~/.claude/scripts), with TZ pinned so dates and the zone label are the same
on every machine. The exact wording is pinned in-process against a fixed
`now`.

Coverage:
  - nothing stored: no token, `free_resets` null, a plain "none recorded"
  - mixed kinds: the exact token and line for a weekly and a model reset
  - a reset past its expiry is dropped from the count and the line
  - the 72-hour mark (`!`, amber unless NO_COLOR) and no mark just past it
  - a reading over 14 days old says "re-check" (`?` on the token)
  - state written before 0.33.0 (no resets file) and a resets file missing
    its optional fields both still load
  - calibrating a % alone leaves the stored resets untouched; `--reset`
    replaces them, `--no-resets` empties them, a naive expiry is refused
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(REPO_ROOT, "bin")
STATUSLINE = os.path.join(BIN, "usage-statusline.py")
CALIBRATE = os.path.join(BIN, "usage-calibrate-fable.py")
TZ = "America/New_York"

sys.path.insert(0, BIN)
import usage_common  # noqa: E402


def run_script(script, home, args=None, payload=None, extra_env=None):
    env = {
        k: v for k, v in os.environ.items()
        if not k.startswith("CLAUDE_USAGE") and k not in ("CLAUDE_CODE_SESSION_ID", "NO_COLOR")
    }
    env["HOME"] = home
    env["USERPROFILE"] = home
    env["PYTHONUTF8"] = "1"
    env["TZ"] = TZ
    env["CLAUDE_USAGE_OAUTH_PULL"] = "0"  # never the network or the keychain from a test
    env["CLAUDE_USAGE_SCAN_WAIT"] = "1"
    env["PATH"] = os.environ.get("PATH", "/usr/bin:/bin")
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, script] + (args or []),
        input=json.dumps(payload) if payload is not None else "",
        capture_output=True, text=True, encoding="utf-8", env=env,
        cwd=home, timeout=30,
    )


class IsolatedHome(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = self._tmp.name
        self.scripts = os.path.join(self.home, ".claude", "scripts")
        os.makedirs(self.scripts, exist_ok=True)
        os.makedirs(os.path.join(self.home, ".claude", "projects"), exist_ok=True)
        shutil.copy2(os.path.join(BIN, "tokens-since.py"), self.scripts)
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.resets_path = os.path.join(self.scripts, "usage-free-resets.json")

    def tearDown(self):
        self._tmp.cleanup()

    def write_resets(self, resets, as_of=None, raw=None):
        with open(self.resets_path, "w") as f:
            json.dump(raw if raw is not None else
                      {"as_of": (as_of or self.now).isoformat(), "resets": resets}, f)

    def read_resets(self):
        with open(self.resets_path) as f:
            return json.load(f)

    def payload(self):
        return {
            "model": {"id": "claude-fable-5", "display_name": "Fable 5"},
            "rate_limits": {
                "five_hour": {"used_percentage": 12,
                              "resets_at": int((self.now + timedelta(hours=3)).timestamp())},
                "seven_day": {"used_percentage": 40,
                              "resets_at": int((self.now + timedelta(days=4)).timestamp())},
            },
        }

    def bar(self, extra_env=None):
        r = run_script(STATUSLINE, self.home, payload=self.payload(), extra_env=extra_env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def bar_json(self):
        r = run_script(STATUSLINE, self.home, args=["--json"], payload=self.payload())
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)["free_resets"]

    def show(self):
        r = run_script(CALIBRATE, self.home, args=["--show-resets"])
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def iso(self, delta):
        return (self.now + delta).isoformat()


class NothingStoredTest(IsolatedHome):
    def test_no_file_shows_nothing(self):
        self.assertNotIn("⟲", self.bar())
        self.assertIsNone(self.bar_json())
        self.assertIn("none recorded", self.show())

    def test_an_empty_list_shows_no_token(self):
        self.write_resets([])
        self.assertNotIn("⟲", self.bar())
        self.assertEqual(self.bar_json()["total"], 0)
        self.assertTrue(self.show().startswith("Free resets: none (as of "))

    def test_state_from_before_resets_still_loads(self):
        """An install from before 0.33.0: a live cache written by an older
        version, no resets file at all. The bar renders as it did."""
        with open(os.path.join(self.scripts, "usage-live.json"), "w") as f:
            json.dump({"five_hour_pct": 3, "seven_day_pct": 9,
                       "seven_day_resets_at": int((self.now + timedelta(days=4)).timestamp())}, f)
        line = self.bar()
        self.assertIn("5h: 12%", line)
        self.assertNotIn("⟲", line)
        self.assertIsNone(self.bar_json())

    def test_a_resets_file_missing_optional_fields_loads(self):
        self.write_resets(None, raw={"resets": [{"kind": "weekly", "count": 2,
                                                 "expires": self.iso(timedelta(days=9))}]})
        self.assertIn("⟲2?", self.bar())  # no as_of: can't vouch for it, so "?"
        line = self.show()
        self.assertTrue(line.startswith("Free resets: 2 (2 weekly, use by "), line)
        self.assertTrue(line.endswith("as of an unknown date, re-check"), line)


class MixedKindsTest(IsolatedHome):
    def test_token_and_json_for_two_kinds(self):
        self.write_resets([
            {"kind": "weekly", "count": 1, "expires": self.iso(timedelta(days=9))},
            {"kind": "Fable", "count": 3, "expires": (self.now + timedelta(days=98)).date().isoformat()},
        ])
        line = self.bar()
        self.assertIn(" | ⟲4", line)
        self.assertNotIn("⟲4!", line)
        data = self.bar_json()
        self.assertEqual(data["total"], 4)
        self.assertEqual([i["kind"] for i in data["items"]], ["weekly", "Fable"])
        self.assertFalse(data["soon"])
        self.assertFalse(data["stale"])
        self.assertTrue(data["line"].startswith("Free resets: 4 (1 weekly, use by "))
        self.assertIn("; 3 Fable, use by ", data["line"])

    def test_expired_reset_is_dropped(self):
        self.write_resets([
            {"kind": "weekly", "count": 1, "expires": self.iso(-timedelta(hours=1))},
            {"kind": "Fable", "count": 3, "expires": self.iso(timedelta(days=30))},
        ])
        line = self.bar()
        self.assertIn("⟲3", line)
        self.assertNotIn("⟲4", line)
        shown = self.show()
        self.assertTrue(shown.startswith("Free resets: 3 (3 Fable, use by "), shown)
        self.assertNotIn("weekly", shown)

    def test_all_expired_shows_nothing_on_the_bar(self):
        self.write_resets([{"kind": "weekly", "count": 1, "expires": self.iso(-timedelta(minutes=5))}])
        self.assertNotIn("⟲", self.bar())
        self.assertTrue(self.show().startswith("Free resets: none"))


class SoonAndStaleTest(IsolatedHome):
    def test_inside_72_hours_is_marked(self):
        self.write_resets([{"kind": "weekly", "count": 1, "expires": self.iso(timedelta(hours=48))}])
        self.assertIn("⟲1!", self.bar(extra_env={"NO_COLOR": "1"}))
        self.assertIn("\033[33m⟲1!\033[0m", self.bar())
        self.assertTrue(self.bar_json()["soon"])
        self.assertIn("(expires in ", self.show())

    def test_just_past_72_hours_is_not_marked(self):
        self.write_resets([{"kind": "weekly", "count": 1, "expires": self.iso(timedelta(hours=73))}])
        line = self.bar()
        self.assertIn("⟲1", line)
        self.assertNotIn("⟲1!", line)
        self.assertNotIn("expires in", self.show())

    def test_reading_over_14_days_old_says_recheck(self):
        self.write_resets([{"kind": "Fable", "count": 3, "expires": self.iso(timedelta(days=60))}],
                          as_of=self.now - timedelta(days=15))
        self.assertIn("⟲3?", self.bar())
        self.assertTrue(self.show().endswith(", re-check"))
        self.assertTrue(self.bar_json()["stale"])

    def test_reading_under_14_days_old_is_current(self):
        self.write_resets([{"kind": "Fable", "count": 3, "expires": self.iso(timedelta(days=60))}],
                          as_of=self.now - timedelta(days=13))
        self.assertNotIn("⟲3?", self.bar())
        self.assertNotIn("re-check", self.show())


class CalibrateArgumentsTest(IsolatedHome):
    def test_reset_arguments_write_and_show(self):
        r = run_script(CALIBRATE, self.home, args=[
            "--reset", "weekly,1,2026-12-10T17:00:00-05:00",
            "--reset", "Fable,3,2027-03-09,model pool only",
            "--as-of", "2026-12-01T01:20:00-05:00"])
        self.assertEqual(r.returncode, 0, r.stderr)
        state = self.read_resets()
        self.assertEqual(state["as_of"], "2026-12-01T01:20:00-05:00")
        self.assertEqual(state["resets"], [
            {"kind": "weekly", "count": 1, "expires": "2026-12-10T17:00:00-05:00"},
            {"kind": "Fable", "count": 3, "expires": "2027-03-09", "note": "model pool only"},
        ])

    def test_percent_alone_leaves_resets_untouched(self):
        self.write_resets([{"kind": "Fable", "count": 3, "expires": self.iso(timedelta(days=60))}])
        before = self.read_resets()
        with open(os.path.join(self.scripts, "usage-live.json"), "w") as f:
            json.dump({"seven_day_pct": 40,
                       "seven_day_resets_at": int((self.now + timedelta(days=4)).timestamp())}, f)
        r = run_script(CALIBRATE, self.home, args=["50"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read_resets(), before)
        self.assertTrue(os.path.exists(os.path.join(self.scripts, "usage-fable-calibration.json")))

    def test_no_resets_empties_the_list(self):
        self.write_resets([{"kind": "Fable", "count": 3, "expires": self.iso(timedelta(days=60))}])
        r = run_script(CALIBRATE, self.home, args=["--no-resets"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read_resets()["resets"], [])

    def test_naive_expiry_is_refused_and_nothing_written(self):
        self.write_resets([{"kind": "Fable", "count": 3, "expires": self.iso(timedelta(days=60))}])
        before = self.read_resets()
        r = run_script(CALIBRATE, self.home, args=["--reset", "weekly,1,2026-12-10T17:00:00"])
        self.assertEqual(r.returncode, 2)
        self.assertIn("with its zone", r.stderr)
        self.assertEqual(self.read_resets(), before)

    def test_no_arguments_is_a_usage_error(self):
        r = run_script(CALIBRATE, self.home)
        self.assertEqual(r.returncode, 2)
        self.assertIn("usage:", r.stderr)


@unittest.skipUnless(hasattr(time, "tzset"), "needs time.tzset to pin the zone in-process")
class ExactWordingTest(unittest.TestCase):
    """The words themselves, against a fixed `now`: the reading taken on Tue
    1 Dec 2026 at 01:20 ET (one weekly reset to Thu 10 Dec 5:00 PM ET, three
    model resets to 9 Mar 2027)."""

    def setUp(self):
        self._tz = os.environ.get("TZ")
        os.environ["TZ"] = TZ
        time.tzset()
        self.state = {"as_of": "2026-12-01T01:20:00-05:00", "resets": [
            {"kind": "weekly", "count": 1, "expires": "2026-12-10T17:00:00-05:00", "note": None},
            {"kind": "Fable", "count": 3, "expires": "2027-03-09", "note": None},
        ]}

    def tearDown(self):
        if self._tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = self._tz
        time.tzset()

    def view(self, now):
        return usage_common.free_resets_view(now, self.state)

    def test_reading_day(self):
        now = datetime(2026, 12, 1, 6, 30, tzinfo=timezone.utc)
        view = self.view(now)
        self.assertEqual(usage_common.fmt_free_resets_token(view), "⟲4")
        self.assertEqual(
            usage_common.fmt_free_resets_line(view, now),
            "Free resets: 4 (1 weekly, use by Thu 10 Dec 5:00 PM ET; 3 Fable, use by Tue 9 Mar 2027), as of Tue 1 Dec")

    def test_two_days_before_the_weekly_one_expires(self):
        now = datetime(2026, 12, 8, 22, 0, tzinfo=timezone.utc)  # Tue 8 Dec 5:00 PM ET
        view = self.view(now)
        self.assertEqual(usage_common.fmt_free_resets_token(view, color=False), "⟲4!")
        self.assertIn("1 weekly, use by Thu 10 Dec 5:00 PM ET (expires in 2d 0h!)",
                      usage_common.fmt_free_resets_line(view, now))

    def test_after_the_weekly_one_expires(self):
        now = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
        view = self.view(now)
        self.assertEqual(usage_common.fmt_free_resets_token(view), "⟲3")
        self.assertEqual(usage_common.fmt_free_resets_line(view, now),
                         "Free resets: 3 (3 Fable, use by Tue 9 Mar 2027), as of Tue 1 Dec")

    def test_stale_after_two_weeks(self):
        now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
        view = self.view(now)
        self.assertEqual(usage_common.fmt_free_resets_token(view), "⟲3?")
        self.assertTrue(usage_common.fmt_free_resets_line(view, now).endswith("as of Tue 1 Dec, re-check"))

    def test_the_model_resets_count_through_their_last_day(self):
        view = self.view(datetime(2027, 3, 10, 4, 0, tzinfo=timezone.utc))  # 11 PM ET on 9 Mar
        self.assertEqual(view["total"], 3)
        view = self.view(datetime(2027, 3, 10, 5, 30, tzinfo=timezone.utc))  # past midnight ET
        self.assertEqual(view["total"], 0)


if __name__ == "__main__":
    unittest.main()

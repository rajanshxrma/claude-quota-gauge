"""The live per-model weekly reading (0.32.0).

Until 0.31 the tracked model's weekly % (Fable, on the Max plan) could only
be ESTIMATED: rate_limits never carried the per-model pool, so the gauge
projected it from local token counts against a hand-calibrated cap. On
2 Nov 2026 that estimate read 109% while the account's real number was 80%.
Anthropic's own usage endpoint (the call Claude Code's /usage screen makes)
reports every weekly pool the account has, so the gauge now reads the real
number and keeps the estimate only as the fallback.

Three things are pinned here:
  1. `pools_from()` reads the response shape of 2 Nov 2026 (a scrubbed copy
     is tests/fixtures/oauth-usage-2026-11-02.json): the shared weekly pool
     and the model-scoped one, with its share of the weekly budget; and it
     returns nothing for garbage.
  2. The status line shows the live reading (and says so in its JSON) even
     with no calibration on file, and stops trusting it once it is older
     than CLAUDE_USAGE_LIVE_MAX_AGE_S or its window has reset.
  3. The pull script never reaches the network or the keychain when
     CLAUDE_USAGE_OAUTH_PULL=0, and reads a fixture instead of the network
     when CLAUDE_USAGE_OAUTH_FIXTURE names one; what it writes holds only
     percentages, reset times and shares.

Run with:  python3 -m unittest discover -s tests -v
"""
import importlib.util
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
PULL = os.path.join(BIN, "usage-oauth-pull.py")
FIXTURE = os.path.join(REPO_ROOT, "tests", "fixtures", "oauth-usage-2026-11-02.json")


def load_pull_module():
    spec = importlib.util.spec_from_file_location("usage_oauth_pull", PULL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run(script, home, args=None, payload=None, extra_env=None):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("CLAUDE_USAGE") and k != "CLAUDE_CODE_SESSION_ID"}
    env["HOME"] = home
    env["USERPROFILE"] = home
    env["PYTHONUTF8"] = "1"
    env["CLAUDE_USAGE_OAUTH_PULL"] = "0"  # the default here: no network, no keychain
    env["CLAUDE_USAGE_SCAN_WAIT"] = "1"
    env["PATH"] = os.environ.get("PATH", "/usr/bin:/bin")
    if extra_env:
        env.update(extra_env)
    return subprocess.run([sys.executable, script] + (args or []),
                          input=json.dumps(payload) if payload is not None else None,
                          capture_output=True, text=True, encoding="utf-8", env=env, cwd=home, timeout=60)


def payload(now):
    five = int((now + timedelta(hours=3)).timestamp())
    week = int((now + timedelta(days=4, hours=22)).timestamp())
    return {"model": {"id": "claude-fable-5-1", "display_name": "Fable 5.1"},
            "rate_limits": {"five_hour": {"used_percentage": 8, "resets_at": five},
                            "seven_day": {"used_percentage": 71, "resets_at": week}}}


class PoolsFromTheRealShape(unittest.TestCase):
    def setUp(self):
        self.m = load_pull_module()
        with open(FIXTURE) as f:
            self.fx = json.load(f)

    def test_reads_the_shared_and_the_scoped_pool(self):
        pools = self.m.pools_from(self.fx)
        self.assertEqual(pools["seven_day"]["pct"], 71)
        self.assertEqual(pools["fable"]["pct"], 80)
        self.assertEqual(pools["fable"]["display_name"], "Fable")
        self.assertEqual(pools["fable"]["severity"], "warning")
        self.assertEqual(pools["fable"]["share"], {"used_of_weekly": 40, "allowance_of_weekly": 50})
        want = int(datetime(2026, 11, 7, 9, 0, 0, tzinfo=timezone.utc).timestamp())
        self.assertEqual(pools["fable"]["resets_at"], want)
        self.assertEqual(pools["seven_day"]["resets_at"], want)

    def test_tracked_pool_matches_by_substring_case_insensitively(self):
        pools = self.m.pools_from(self.fx)
        self.assertEqual(self.m.tracked_pool(pools, "fable")["pct"], 80)
        self.assertEqual(self.m.tracked_pool(pools, "FABLE")["pct"], 80)
        self.assertIsNone(self.m.tracked_pool(pools, "opus"))

    def test_the_older_flat_objects_are_read_when_set(self):
        pools = self.m.pools_from({"seven_day_opus": {"utilization": 12.5, "resets_at": 1794042000},
                                   "five_hour": {"utilization": 3, "resets_at": None}})
        self.assertEqual(pools["opus"]["pct"], 12.5)
        self.assertEqual(pools["opus"]["resets_at"], 1794042000)
        self.assertEqual(pools["five_hour"]["pct"], 3)

    def test_the_5_hour_limit_is_read_under_the_name_the_server_gives_it(self):
        # `limits` calls it "session", not "five_hour".
        for kind in ("session", "five_hour"):
            pools = self.m.pools_from({"five_hour": None, "limits": [
                {"kind": kind, "percent": 38, "severity": "normal", "resets_at": 1794042000}]})
            self.assertEqual(pools["five_hour"]["pct"], 38, kind)
            self.assertEqual(pools["five_hour"]["resets_at"], 1794042000)

    def test_garbage_gives_nothing(self):
        self.assertEqual(self.m.pools_from(None), {})
        self.assertEqual(self.m.pools_from([1, 2]), {})
        self.assertEqual(self.m.pools_from({"limits": [{"kind": "weekly_scoped", "percent": "x"}]}), {})


class TheStatusLineShowsTheLiveReading(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="cqg-live-")
        self.scripts = os.path.join(self.home, ".claude", "scripts")
        os.makedirs(self.scripts)
        self.now = datetime.now(timezone.utc)
        self.resets = int((self.now + timedelta(days=4, hours=22)).timestamp())

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def write_live(self, pct=80, age_s=10, resets_at=None):
        with open(os.path.join(self.scripts, "usage-oauth.json"), "w") as f:
            json.dump({"fetched_at": time.time() - age_s,
                       "pools": {"seven_day": {"pct": 71, "resets_at": self.resets, "severity": "normal", "display_name": "seven_day"},
                                 "fable": {"pct": pct, "resets_at": resets_at if resets_at is not None else self.resets,
                                           "severity": "warning", "display_name": "Fable",
                                           "share": {"used_of_weekly": 40, "allowance_of_weekly": 50}}}}, f)

    def tracked(self, extra_env=None):
        r = run(STATUSLINE, self.home, ["--json"], payload(self.now), extra_env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)["tracked_model"], r

    def test_live_reading_shown_with_no_calibration_at_all(self):
        self.write_live(pct=80)
        tracked, r = self.tracked()
        self.assertIsNotNone(tracked, "no calibration file, but the live reading should still show")
        self.assertEqual(tracked["pct"], 80)
        self.assertEqual(tracked["source"], "live")
        self.assertFalse(tracked["stale"])
        self.assertEqual(tracked["resets_at"], self.resets)
        self.assertEqual(tracked["share"]["allowance_of_weekly"], 50)
        bar = run(STATUSLINE, self.home, None, payload(self.now)).stdout
        self.assertIn("fable: 80%", bar)

    def test_the_live_reading_beats_a_wrong_estimate(self):
        # A calibration that would project far past the truth (the 109%
        # of 2 Nov 2026): the live 80 wins, and nothing says stale.
        with open(os.path.join(self.scripts, "usage-fable-calibration.json"), "w") as f:
            json.dump({"calibrated_at": (self.now - timedelta(hours=1)).isoformat(), "tracked_model": "fable",
                       "pct": 100, "window_start": (self.now - timedelta(days=2)).isoformat(),
                       "next_reset": datetime.fromtimestamp(self.resets, tz=timezone.utc).isoformat(),
                       "tokens_at_cal": 0, "seven_day_pct_at_cal": 71, "local_total_at_cal": 0,
                       "cap": 1.0, "cap_derived_at": self.now.isoformat(), "model": "anchor-v2"}, f)
        self.write_live(pct=80)
        tracked, _ = self.tracked()
        self.assertEqual(tracked["pct"], 80)
        self.assertEqual(tracked["source"], "live")

    def test_an_old_reading_is_not_live(self):
        self.write_live(pct=80, age_s=3 * 3600)
        tracked, _ = self.tracked()
        self.assertIsNone(tracked, "a 3h-old reading with no calibration must fall back, and there is nothing to fall back to")

    def test_the_max_age_is_configurable(self):
        self.write_live(pct=80, age_s=20 * 60)
        self.assertEqual(self.tracked()[0]["pct"], 80)  # 20 min old: live under the default 30 min
        self.assertIsNone(self.tracked({"CLAUDE_USAGE_LIVE_MAX_AGE_S": "600"})[0])

    def test_a_reading_from_a_window_that_has_reset_is_not_live(self):
        self.write_live(pct=80, age_s=10, resets_at=int(self.now.timestamp()) - 60)
        self.assertIsNone(self.tracked()[0])

    def test_pull_off_never_starts_a_pull_but_still_reads_a_fresh_file(self):
        # Every test here runs with the pull off, so this is also the suite's
        # own guarantee: no lock, no pull, no network, no keychain.
        self.assertIsNone(self.tracked()[0])
        self.assertFalse(os.path.exists(os.path.join(self.scripts, "usage-oauth.lock")))
        self.assertFalse(os.path.exists(os.path.join(self.scripts, "usage-oauth.json")))
        self.write_live(pct=80)
        self.assertEqual(self.tracked()[0]["pct"], 80)


class ThePullScript(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="cqg-pull-")
        self.scripts = os.path.join(self.home, ".claude", "scripts")
        os.makedirs(self.scripts)
        # The script writes next to itself, so it runs from a copy inside the throwaway home.
        for name in ("usage-oauth-pull.py", "usage_common.py"):
            shutil.copy(os.path.join(BIN, name), os.path.join(self.scripts, name))
        self.pull = os.path.join(self.scripts, "usage-oauth-pull.py")
        self.out = os.path.join(self.scripts, "usage-oauth.json")

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def test_disabled_writes_nothing_and_exits_zero(self):
        r = run(self.pull, self.home, ["--force"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(self.out))
        self.assertIn("no usage data", r.stdout)

    def test_a_fixture_response_lands_as_percentages_only(self):
        r = run(self.pull, self.home, ["--force", "--no-anchor"],
                extra_env={"CLAUDE_USAGE_OAUTH_PULL": "1", "CLAUDE_USAGE_OAUTH_FIXTURE": FIXTURE})
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.out) as f:
            data = json.load(f)
        self.assertEqual(data["pools"]["fable"]["pct"], 80)
        self.assertEqual(data["pools"]["seven_day"]["pct"], 71)
        self.assertLess(time.time() - data["fetched_at"], 30)
        text = open(self.out).read()
        for word in ("token", "Bearer", "sk-ant", "credentials"):
            self.assertNotIn(word, text)
        self.assertIn("fable", r.stdout)
        self.assertIn("80.0%", r.stdout)

    def test_a_limit_it_does_not_know_is_named_not_dropped(self):
        response = os.path.join(self.home, "response.json")
        with open(response, "w") as f:
            json.dump({"limits": [{"kind": "weekly_all", "percent": 26, "resets_at": 1798880400},
                                  {"kind": "session", "percent": 5, "resets_at": 1798640000},
                                  {"kind": "some_new_kind", "percent": 12, "resets_at": 1798640000}]}, f)
        r = run(self.pull, self.home, ["--force", "--no-anchor"],
                extra_env={"CLAUDE_USAGE_OAUTH_PULL": "1", "CLAUDE_USAGE_OAUTH_FIXTURE": response})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("not read: some_new_kind", r.stdout)
        with open(self.out) as f:
            data = json.load(f)
        self.assertEqual(data["unread_limits"], ["some_new_kind"])
        self.assertEqual(set(data["pools"]), {"seven_day", "five_hour"})

    def test_a_response_it_reads_in_full_names_nothing(self):
        r = run(self.pull, self.home, ["--force", "--no-anchor"],
                extra_env={"CLAUDE_USAGE_OAUTH_PULL": "1", "CLAUDE_USAGE_OAUTH_FIXTURE": FIXTURE})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("not read", r.stdout)

    def test_a_fresh_file_is_not_refetched_without_force(self):
        with open(self.out, "w") as f:
            json.dump({"fetched_at": time.time(), "pools": {"fable": {"pct": 1, "resets_at": None}}}, f)
        r = run(self.pull, self.home, ["--json"],
                extra_env={"CLAUDE_USAGE_OAUTH_PULL": "1", "CLAUDE_USAGE_OAUTH_FIXTURE": FIXTURE})
        self.assertEqual(json.loads(r.stdout)["pools"]["fable"]["pct"], 1)


class TheHandsOffFlagToleratesMinutes(unittest.TestCase):
    """A flag written with `minutes` instead of `until` meant the same thing
    (found 2 Nov 2026 by a writer that used the CLI's own flag name)."""

    def test_minutes_from_since(self):
        sys.path.insert(0, BIN)
        import usage_common
        path = os.path.join(tempfile.mkdtemp(prefix="cqg-ho-"), "hands-off.json")
        now = datetime.now(timezone.utc)
        with open(path, "w") as f:
            json.dump({"reason": "walk", "since": now.isoformat(timespec="seconds"), "minutes": 30, "pid": None}, f)
        state = usage_common.hands_off_load(now.timestamp(), path=path, prune=False)
        self.assertIsNotNone(state)
        self.assertAlmostEqual(state["until_ts"], now.timestamp() + 1800, delta=2)
        self.assertIn("HANDS OFF", usage_common.fmt_hands_off(state, now.timestamp(), color=False))


if __name__ == "__main__":
    unittest.main()

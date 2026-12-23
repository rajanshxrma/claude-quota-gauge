"""The background watcher alerts once per window and survives a half-written cache."""
import importlib.util
import json
import os
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESET = 1_800_000_000


class UsageWatchTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        spec = importlib.util.spec_from_file_location(
            "usage_watch_under_test", os.path.join(REPO_ROOT, "bin", "usage-watch.py"))
        self.w = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.w)
        for name in ("CACHE_PATH", "FABLE_CAL_PATH", "STATE_PATH", "HISTORY_PATH"):
            setattr(self.w, name, os.path.join(self._tmp.name, name))
        self.w.THRESHOLD = 85
        self.w.fable_estimate = lambda *a, **k: None
        self.alerts = []
        self.w.notify = lambda title, message: self.alerts.append(message)

    def run_with(self, pct, resets_at):
        with open(self.w.CACHE_PATH, "w") as f:
            json.dump({"five_hour_pct": pct, "five_hour_resets_at": resets_at}, f)
        self.w.main()

    def test_one_alert_when_the_reset_time_flips_by_a_fraction(self):
        for resets_at in (RESET, RESET - 0.001, RESET, RESET - 1):
            self.run_with(90, resets_at)
        self.assertEqual(self.alerts, ["5-hour block at 90% used"])

    def test_the_next_window_alerts_again(self):
        self.run_with(90, RESET)
        self.run_with(90, RESET + 5 * 3600)
        self.assertEqual(len(self.alerts), 2)

    def test_a_cache_caught_mid_write_is_skipped(self):
        with open(self.w.CACHE_PATH, "w") as f:
            f.write('{"five_hour_pct": 9')
        self.w.main()
        self.assertEqual(self.alerts, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)

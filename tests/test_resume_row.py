"""The resume command leads its row (0.31.1), so the full session id is never
cut by the terminal edge: Claude Code truncates an over-long row at its END."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "bin", "statusline.py")
SESSION = "069e0394-24a6-4ebd-af8a-49de2a6e3dc5"
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def render(columns):
    home = tempfile.mkdtemp()
    os.makedirs(os.path.join(home, ".claude", "scripts"), exist_ok=True)
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("CLAUDE_USAGE") and k != "CLAUDE_CODE_SESSION_ID"}
    env.update({"HOME": home, "USERPROFILE": home, "COLUMNS": str(columns), "PYTHONUTF8": "1"})
    payload = {"session_id": SESSION, "model": {"id": "fable-5", "display_name": "Fable 5"},
               "rate_limits": {"five_hour": {"used_percentage": 8, "resets_at": 1793600000},
                               "seven_day": {"used_percentage": 69, "resets_at": 1794042000}},
               "version": "2.1.316"}
    r = subprocess.run([sys.executable, SCRIPT], input=json.dumps(payload), capture_output=True,
                       text=True, encoding="utf-8", env=env, cwd=home, timeout=30)
    return [ANSI.sub("", line) for line in r.stdout.split("\n")]


class ResumeRowTest(unittest.TestCase):
    def test_the_full_id_leads_its_row_on_a_narrow_terminal(self):
        rows = [r for r in render(60) if "--resume" in r]
        self.assertEqual(len(rows), 1, rows)
        row = rows[0]
        self.assertTrue(row.lstrip().startswith(f"↳ claude --resume {SESSION}"), row)
        self.assertIn(SESSION, row)
        self.assertLessEqual(row.index(SESSION) + len(SESSION), 60,
                             "the id must end inside the terminal width")

    def test_the_full_id_leads_its_row_on_a_wide_terminal(self):
        rows = [r for r in render(160) if "--resume" in r]
        self.assertEqual(len(rows), 1, rows)
        self.assertTrue(rows[0].lstrip().startswith(f"↳ claude --resume {SESSION}"), rows[0])


if __name__ == "__main__":
    unittest.main()

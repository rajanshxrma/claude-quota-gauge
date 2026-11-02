"""The resume command keeps its place at the right edge of the gauge row
and is never cut (0.32.0; 0.31.1 had moved it to the left, which Rajan
turned down: "make sure the uuid thing maintains its place on the right").

Why it was cut: the gauge segment carries `⚡` (U+26A1), an East-Asian-wide
glyph that draws two columns, and visible_len() counted one -- so the row
was padded one column too far per such glyph and the terminal cut exactly
that many characters off the end of the session id. visible_len() now
measures real columns, and right_align() trims the LEFT segment when a row
cannot fit at all, so the id stays whole on any width."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.path.join(HERE, "..", "bin")
SCRIPT = os.path.join(BIN, "statusline.py")
SESSION = "069e0394-24a6-4ebd-af8a-49de2a6e3dc5"
ANSI = re.compile(r"\x1b\[[0-9;]*m")
sys.path.insert(0, BIN)
from usage_common import visible_len, right_align, trim_to_width, RIGHT_ALIGN_MARGIN  # noqa: E402


def render(columns):
    home = tempfile.mkdtemp()
    os.makedirs(os.path.join(home, ".claude", "scripts"), exist_ok=True)
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("CLAUDE_USAGE") and k != "CLAUDE_CODE_SESSION_ID"}
    env.update({"HOME": home, "USERPROFILE": home, "COLUMNS": str(columns), "PYTHONUTF8": "1",
                "CLAUDE_USAGE_OAUTH_PULL": "0"})
    payload = {"session_id": SESSION, "model": {"id": "fable-5", "display_name": "Fable 5"},
               "rate_limits": {"five_hour": {"used_percentage": 8, "resets_at": 1793600000},
                               "seven_day": {"used_percentage": 69, "resets_at": 1794042000}},
               "version": "2.1.316"}
    r = subprocess.run([sys.executable, SCRIPT], input=json.dumps(payload), capture_output=True,
                       text=True, encoding="utf-8", env=env, cwd=home, timeout=30)
    return r.stdout.split("\n")


class WidthTest(unittest.TestCase):
    def test_wide_glyphs_count_two_columns(self):
        self.assertEqual(visible_len("⚡"), 2)
        self.assertEqual(visible_len("✋"), 2)
        self.assertEqual(visible_len("→"), 1)
        self.assertEqual(visible_len("abc"), 3)
        self.assertEqual(visible_len("\033[1;31mred\033[0m"), 3)
        self.assertEqual(visible_len("é"), 1)  # a combining accent draws nothing of its own
        self.assertEqual(visible_len("⚡️"), 2)  # a variation selector adds nothing

    def test_right_align_lands_on_the_edge_with_wide_glyphs_on_the_left(self):
        os.environ["COLUMNS"] = "100"
        try:
            row = right_align("gauge ⚡20% ⚡ultracode", "↳ claude --resume " + SESSION)
        finally:
            del os.environ["COLUMNS"]
        self.assertEqual(visible_len(row), 100 - RIGHT_ALIGN_MARGIN)
        self.assertTrue(row.endswith(SESSION))

    def test_the_left_gives_way_when_the_row_cannot_fit(self):
        os.environ["COLUMNS"] = "70"
        try:
            row = right_align("x" * 60 + " ⚡ tail", "↳ claude --resume " + SESSION)
        finally:
            del os.environ["COLUMNS"]
        self.assertTrue(row.endswith(SESSION), row)
        self.assertLessEqual(visible_len(row), 70 - RIGHT_ALIGN_MARGIN)
        self.assertIn("…", row)

    def test_trim_keeps_escapes_and_resets(self):
        cut = trim_to_width("\033[31m" + "a" * 20 + "\033[0m", 10)
        self.assertEqual(visible_len(cut), 10)
        self.assertTrue(cut.startswith("\033[31m"))
        self.assertTrue(cut.endswith("…\033[0m"))
        self.assertEqual(trim_to_width("short", 10), "short")


class ResumeRowTest(unittest.TestCase):
    def rows(self, columns):
        rows = [r for r in render(columns) if "--resume" in r]
        self.assertEqual(len(rows), 1, rows)
        return rows[0]

    def test_the_id_ends_its_row_on_a_wide_terminal(self):
        row = self.rows(160)
        plain = ANSI.sub("", row)
        self.assertTrue(plain.rstrip().endswith(SESSION), plain)
        self.assertLessEqual(visible_len(row), 160 - RIGHT_ALIGN_MARGIN, plain)
        self.assertFalse(plain.lstrip().startswith("↳"), "the gauge segment comes first, the command last")

    def test_the_id_is_whole_at_the_end_of_a_narrow_terminal(self):
        row = self.rows(60)
        plain = ANSI.sub("", row)
        self.assertTrue(plain.rstrip().endswith(SESSION), plain)
        self.assertIn(f"↳ claude --resume {SESSION}", plain)
        self.assertLessEqual(visible_len(row), 60 - RIGHT_ALIGN_MARGIN, plain)


if __name__ == "__main__":
    unittest.main()

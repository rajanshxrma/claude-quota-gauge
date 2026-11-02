---
description: Star claude-quota-gauge on GitHub -- one y/n, right away; stars only on a yes, never asks twice
---

Do this at once, in this order, with no preamble:

1. Run `python3 ~/.claude/scripts/gauge-star.py status --json`.
2. If `starred` is true: one sentence of thanks, then stop. If `answer` is "no": say it is off and that `/gauge-star` turns it back on any time, then stop.
3. Otherwise ask exactly this, as a y/n question and nothing more: "Star claude-quota-gauge on GitHub? One keypress, and it is how the next person finds the gauge. y/n"
4. On a clear yes run `python3 ~/.claude/scripts/gauge-star.py star` and show the line it prints (it stars through the GitHub CLI when that is signed in, otherwise it opens the repository page so they can press Star). On anything else run `python3 ~/.claude/scripts/gauge-star.py decline` and show its line.
5. Never star without a yes, and never bring it up again once an answer is on file.

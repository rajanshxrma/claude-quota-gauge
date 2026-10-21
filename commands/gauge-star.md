---
description: Star claude-quota-gauge on GitHub -- asks first, never stars without a yes
---

The user asked about starring claude-quota-gauge. Do this now:

1. Run `python3 ~/.claude/scripts/gauge-star.py status --json`.
2. If `starred` is true, thank them in one short sentence: this GitHub account has already starred it. Stop there.
3. Otherwise ask, in one short sentence and with no pressure: "If the gauge is useful, a star helps other people find it. Star rajanshxrma/claude-quota-gauge now?"
4. Only if they clearly say yes, run `python3 ~/.claude/scripts/gauge-star.py star` and show the line it prints (it stars through the GitHub CLI when that is signed in, otherwise it opens the repository's page so they can press Star themselves). On anything else, run `python3 ~/.claude/scripts/gauge-star.py decline` and leave it there.
5. Never star without a yes, and don't bring it up again.

#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLAUDE_DIR="$HOME/.claude"
SCRIPTS_DIR="$CLAUDE_DIR/scripts"
COMMANDS_DIR="$CLAUDE_DIR/commands"
ENV_PATH="$CLAUDE_DIR/claude-quota-gauge.env"
MIN_VERSION="2.1.80"

echo "Installing claude-quota-gauge..."

# claude --version preflight -- rate_limits (the two real numbers this tool
# reads) doesn't exist before 2.1.80. The statusline itself handles an old
# version gracefully at runtime (prints "usage: unavailable (Claude Code
# X < 2.1.80)" instead of guessing), but flagging it here too means a friend
# installing this for the first time learns the real requirement up front
# instead of wondering why the bar looks incomplete.
if command -v claude >/dev/null 2>&1; then
  CLAUDE_VERSION="$(claude --version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -1 || true)"
  if [[ -n "$CLAUDE_VERSION" ]]; then
    OLDEST="$(printf '%s\n%s\n' "$CLAUDE_VERSION" "$MIN_VERSION" | sort -V | head -1)"
    if [[ "$OLDEST" == "$CLAUDE_VERSION" && "$CLAUDE_VERSION" != "$MIN_VERSION" ]]; then
      echo "  warning: Claude Code $CLAUDE_VERSION is older than $MIN_VERSION -- the two"
      echo "  real usage numbers (rate_limits) won't be available until you upgrade."
      echo "  The statusline will say so plainly rather than guess; everything else"
      echo "  here still installs fine."
    fi
  fi
else
  echo "  note: couldn't find \`claude\` on PATH to check its version -- skipping the"
  echo "  Claude Code $MIN_VERSION+ requirement check."
fi

mkdir -p "$SCRIPTS_DIR" "$COMMANDS_DIR"

# 0.33.0 had no place for a person's own changes, so the first install over it
# copies any file that is not what it shipped. The commit is 0.33.0's.
if [[ "$(cat "$CLAUDE_DIR/claude-quota-gauge-version" 2>/dev/null)" == "0.33.0" ]]; then
  SAVED=""
  for FILE in $(cd "$SCRIPT_DIR" && ls bin/*.py commands/*.md); do
    INSTALLED="$SCRIPTS_DIR/${FILE##*/}"
    [[ "$FILE" == bin/* ]] || INSTALLED="$COMMANDS_DIR/${FILE##*/}"
    [[ -f "$INSTALLED" ]] || continue
    git -C "$SCRIPT_DIR" show "b6c97e62613ba298d5659703336588964a05e16d:$FILE" 2>/dev/null | cmp -s - "$INSTALLED" && continue
    COPY="$INSTALLED.$(date +%F).bak"
    [[ -e "$COPY" ]] || cp -p "$INSTALLED" "$COPY"
    SAVED="$SAVED $COPY"
  done
  [[ -z "$SAVED" ]] || echo "  saved the files you had changed:$SAVED"
fi

cp "$SCRIPT_DIR"/bin/*.py "$SCRIPTS_DIR/"
chmod +x "$SCRIPTS_DIR"/*.py
for COMMAND in pending gauge-calibrate progress gauge-star; do
  if grep -qs "claude-quota-gauge: keep" "$COMMANDS_DIR/$COMMAND.md"; then
    echo "  kept your own /$COMMAND"
  else
    cp "$SCRIPT_DIR/commands/$COMMAND.md" "$COMMANDS_DIR/"
  fi
done
echo "  copied scripts to $SCRIPTS_DIR"
echo "  copied /pending, /gauge-calibrate, /progress and /gauge-star to $COMMANDS_DIR"

# Records the installed version so update-check-session-hook.py has something
# to compare the latest upstream VERSION against. Re-running install.sh after
# a `git pull` (the manual update path) naturally refreshes this too.
if [[ -f "$SCRIPT_DIR/VERSION" ]]; then
  cp "$SCRIPT_DIR/VERSION" "$CLAUDE_DIR/claude-quota-gauge-version"
  echo "  recorded installed version ($(cat "$SCRIPT_DIR/VERSION")) for the update checker"
fi

# What was just installed is what the person chose, so the next session must
# not undo it to finish an update that was cut short earlier. Done here, not
# after the questions below, which can be left unanswered.
rm -f "$CLAUDE_DIR/claude-quota-gauge-previous/in-progress.json"

# Scaffold the config file so every optional variable is discoverable in one
# place -- every value stays commented out (i.e. still defaulted) until you
# choose to change it. Never overwrites an existing config.
if [[ -f "$ENV_PATH" ]]; then
  echo "  config already exists at $ENV_PATH, left it alone"
elif [[ -f "$CLAUDE_DIR/usage-calibrator.env" ]]; then
  echo "  found existing config at the old path (~/.claude/usage-calibrator.env)"
  echo "    -- still works (scripts fall back to it), left it as-is"
else
  cp "$SCRIPT_DIR/config/claude-quota-gauge.env.example" "$ENV_PATH"
  echo "  copied config/claude-quota-gauge.env.example to $ENV_PATH"
fi

echo ""
read -r -p "Wire the statusline and hooks into ~/.claude/settings.json now? [Y/n] " REPLY
REPLY="${REPLY:-Y}"
if [[ "$REPLY" =~ ^[Yy] ]]; then
  # One table of every hook, shared with the daily updater (0.29.0), so a
  # release that adds a hook reaches existing installs without a re-run.
  python3 "$SCRIPTS_DIR/wire_settings.py" --settings "$CLAUDE_DIR/settings.json" --scripts-dir "$SCRIPTS_DIR"
else
  echo "  skipped. Add these to ~/.claude/settings.json yourself:"
  echo '    "statusLine": { "type": "command", "command": "python3 '"$SCRIPTS_DIR"'/statusline.py", "refreshInterval": 2 }'
  echo '    "hooks": { "SessionStart": [ { "hooks": [ { "type": "command", "command": "python3 '"$SCRIPTS_DIR"'/usage-session-hook.py", "timeout": 15 } ] } ], { "hooks": [ { "type": "command", "command": "python3 '"$SCRIPTS_DIR"'/update-check-session-hook.py", "timeout": 8 } ] } ], "UserPromptSubmit": [ { "hooks": [ { "type": "command", "command": "python3 '"$SCRIPTS_DIR"'/theme-watch-prompt-hook.py", "timeout": 5 } ] } ], { "hooks": [ { "type": "command", "command": "python3 '"$SCRIPTS_DIR"'/fable-stale-prompt-hook.py", "timeout": 5 } ] }, { "hooks": [ { "type": "command", "command": "python3 '"$SCRIPTS_DIR"'/title-collision-prompt-hook.py", "timeout": 10 } ] } ], "PostToolUse": [ { "matcher": "Agent", "hooks": [ { "type": "command", "command": "python3 '"$SCRIPTS_DIR"'/fable-agent-posttooluse-hook.py", "timeout": 5, "async": true } ] } ], "PreModelSwitch": [ { "hooks": [ { "type": "command", "command": "python3 '"$SCRIPTS_DIR"'/model-switch-hook.py", "timeout": 10 } ] } ], "PostModelSwitch": [ { "hooks": [ { "type": "command", "command": "python3 '"$SCRIPTS_DIR"'/model-switch-hook.py", "timeout": 5, "async": true } ] } ] }'
  echo "  and, for the automatic activity row, this hook on UserPromptSubmit, Stop, and"
  echo "  (with \"matcher\": \"*\") PreToolUse, PostToolUse and PostToolUseFailure:"
  echo '    { "type": "command", "command": "python3 '"$SCRIPTS_DIR"'/work-activity-hook.py 2>/dev/null || true", "timeout": 5, "async": true }'
fi

# --- Optional: pending tracking -------------------------------------------
# Off by default, by design -- the `pending: N` segment only ever appears
# once a PENDING.md file actually exists somewhere the statusline looks.
# Explained in full here (not just linked in README) so a first-time
# installer sees exactly what it is before deciding, rather than either
# never discovering it or getting it forced on unasked.
echo ""
echo "One more optional feature: pending tracking."
echo ""
echo "  The statusline can show a running 'pending: N' count -- parked issues"
echo "  or open questions, one '## ' heading per item in a PENDING.md file"
echo "  (a sibling convention to CLAUDE.md/AGENTS.md). Headings with RESOLVED"
echo "  in the title stay in the file for reference but don't count. It's a"
echo "  standing, ambient reminder in your bar that something's still open --"
echo "  a /pending <what's parked> command (already installed) adds one from"
echo "  inside any session."
echo ""
echo "  Off by default: nothing shows until a PENDING.md exists somewhere"
echo "  claude-quota-gauge looks (./PENDING.md in your cwd, then"
echo "  ~/.claude/PENDING.md, or wherever CLAUDE_USAGE_PENDING_FILE points)."
echo ""
read -r -p "Create a starter ~/.claude/PENDING.md now so pending: N shows up? [y/N] " PENDING_REPLY
PENDING_REPLY="${PENDING_REPLY:-N}"
if [[ "$PENDING_REPLY" =~ ^[Yy] ]]; then
  PENDING_PATH="$CLAUDE_DIR/PENDING.md"
  if [[ -f "$PENDING_PATH" ]]; then
    echo "  $PENDING_PATH already exists, left it alone"
  else
    cp "$SCRIPT_DIR/examples/PENDING.md" "$PENDING_PATH" 2>/dev/null || cat > "$PENDING_PATH" <<'MDEOF'
# PENDING

Parked issues and open questions -- one `## ` heading per item, newest on
top. Written with enough detail that a cold session (yours next week, or a
different model entirely) can pick one up without re-deriving context.

A heading with "RESOLVED" in it (any case) still lives here for reference
but is excluded from the `pending: N` count -- close things out by editing
the title, not by deleting the section.
MDEOF
    echo "  created $PENDING_PATH -- pending: 0 will show in your statusline"
    echo "  (once the settings wiring above is applied). Add an item any time"
    echo "  with /pending <what's parked>."
  fi
else
  echo "  skipped -- pending stays off, exactly as designed. Enable it later"
  echo "  any time by creating ~/.claude/PENDING.md (see examples/PENDING.md"
  echo "  for the shape), or a ./PENDING.md in a specific project, or by"
  echo "  pointing CLAUDE_USAGE_PENDING_FILE at a file of your choice in"
  echo "  $ENV_PATH."
fi

echo ""
echo "======================================================================"
echo "Done. Here's what to expect:"
echo ""
echo "  Right away, once Claude Code renders a statusline (usually within a"
echo "  few seconds of opening a session): your real 5h and weekly % --"
echo "  Anthropic's own numbers via rate_limits, no calibration step, nothing"
echo "  to run by hand. If Claude Code is older than $MIN_VERSION, the bar"
echo "  says so plainly there instead of showing a number."
echo ""
echo "  On by default, on every account: the gauge also reads Anthropic's usage"
echo "  endpoint with the sign-in token Claude Code already holds. If your account"
echo "  has a separate weekly pool for one model (e.g. Fable), its % then shows"
echo "  too. /gauge-calibrate forces a fresh read. To turn the read off, put"
echo "  CLAUDE_USAGE_OAUTH_PULL=0 in $ENV_PATH."
echo ""
echo "  Optional, opt-in separately:"
echo "    - the 'pending: N' count -- set up above, or any time later"
echo "    - a background launchd watcher for threshold notifications, and"
echo "      macOS UI-theme-drift detection (CLAUDE_USAGE_THEME_WATCH=1)"
echo ""
echo "  A third statusline line while a session works: by itself, how long the"
echo "  turn has been running, its tool calls so far and the tool running now;"
echo "  and when a session puts up a work progress bar for a long task (each"
echo "  session is told how at its start, or /progress <task>), the bar instead:"
echo "  named steps, elapsed time, time left. See README."
echo ""
echo "  Also on by default: a once-a-day check with GitHub for a newer tagged"
echo "  release, which it installs by itself and tells you about. To be told only,"
echo "  put CLAUDE_QUOTA_GAUGE_AUTO_UPDATE=0 in $ENV_PATH."
echo "  See README for exactly what it does."
echo ""
echo "  All optional config lives in one place: $ENV_PATH"
echo "  Full details on every feature: README.md"
echo "======================================================================"

# The star ask (0.27.0, asked of everyone since 0.31.0): once per machine, only in a
# terminal, one line, never starring without a yes. It
# stays silent otherwise and never fails the install.
python3 "$SCRIPTS_DIR/gauge-star.py" ask || true

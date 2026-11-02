#!/usr/bin/env python3
"""Wires claude-quota-gauge's status line and hooks into ~/.claude/settings.json
(0.29.0). One table of every hook this version expects, used by both paths
that touch settings.json:

  - install.sh runs this file (after asking first, as it always has), and
    it adds everything in the table that is missing, plus the status line.
  - The daily updater (update-check-session-hook.py) imports it after an
    update and at each session start, and adds the hooks a release brought
    in, so a new hook reaches every install without anyone running a
    command. It adds hooks only, never the status line, and never a hook
    the person removed after it was wired once (see the ledger below).

Rules both paths share:
  - Adds only. Nothing the person wrote is removed or edited, in hooks or
    anywhere else in the file; a hook counts as present when any command on
    that event runs the same script, however that command is written.
  - Each hook once. A second run adds nothing.
  - A backup before the first change: settings.json.pre-<version>.bak,
    written once per version and never overwritten.
  - A file that is not valid JSON is left exactly as it is.
  - The write is atomic (a temp file renamed over the real one, through a
    symlink if settings.json is one) under a lock, so two sessions starting
    at the same moment cannot interleave.

The ledger (~/.claude/claude-quota-gauge-wiring.json) records every hook this
tool has wired or found in place. The updater wires only hooks the ledger has
never seen, so a hook the person took out stays out. Running install.sh again
is the explicit way to put everything back.

Run as a script (what install.sh does):
    python3 wire_settings.py [--settings PATH] [--scripts-dir DIR] [--dry-run]
"""
import json
import os
import sys

try:
    import fcntl
except ImportError:  # Windows: the write stays atomic, only the cross-process lock is lost
    fcntl = None

# Every hook the current version expects. event, matcher (None for events that
# take none), script, suffix appended to the command, timeout, async, and the
# version that first wired it. `quiet` keeps a stderr line from an optional
# hook out of the person's session.
QUIET = " 2>/dev/null || true"
HOOKS = (
    {"event": "SessionStart", "matcher": None, "script": "usage-session-hook.py",
     "suffix": "", "timeout": 15, "async": False, "since": "0.8.0"},
    {"event": "SessionStart", "matcher": None, "script": "update-check-session-hook.py",
     "suffix": "", "timeout": 8, "async": False, "since": "0.15.0",
     "note": "checks at most once/24h for a newer claude-quota-gauge and applies it;\n"
             "  CLAUDE_QUOTA_GAUGE_AUTO_UPDATE=0 for notify-only"},
    {"event": "UserPromptSubmit", "matcher": None, "script": "theme-watch-prompt-hook.py",
     "suffix": "", "timeout": 5, "async": False, "since": "0.6.0",
     "note": "no-ops unless CLAUDE_USAGE_THEME_WATCH=1 is set"},
    {"event": "UserPromptSubmit", "matcher": None, "script": "fable-stale-prompt-hook.py",
     "suffix": "", "timeout": 5, "async": False, "since": "0.8.1",
     "note": "no-ops unless the tracked-model weekly estimate is stale mid-session"},
    {"event": "UserPromptSubmit", "matcher": None, "script": "title-collision-prompt-hook.py",
     "suffix": "", "timeout": 10, "async": False, "since": "0.14.0",
     "note": "no-ops unless the session-title chip collides with another open session's title"},
    {"event": "PostToolUse", "matcher": "Agent", "script": "fable-agent-posttooluse-hook.py",
     "suffix": QUIET, "timeout": 5, "async": True, "since": "0.10.0",
     "note": "no-ops unless an Agent call dispatches model=\"fable\""},
    # One script serves both model-switch events (Claude Code >= 2.1.251; an
    # older CLI never fires them). Pre is synchronous because it may annotate
    # or, opt-in, deny the switch; Post is async.
    {"event": "PreModelSwitch", "matcher": None, "script": "model-switch-hook.py",
     "suffix": "", "timeout": 10, "async": False, "since": "0.20.0",
     "note": "annotates each model switch with live usage; blocking is off unless\n"
             "  CLAUDE_USAGE_SWITCH_BLOCK_PCT is set"},
    {"event": "PostModelSwitch", "matcher": None, "script": "model-switch-hook.py",
     "suffix": "", "timeout": 5, "async": True, "since": "0.20.0"},
    # The automatic activity row (0.28.0): async on every event, so it never
    # holds up a tool call or a prompt.
    {"event": "UserPromptSubmit", "matcher": None, "script": "work-activity-hook.py",
     "suffix": QUIET, "timeout": 5, "async": True, "since": "0.28.0"},
    {"event": "PreToolUse", "matcher": "*", "script": "work-activity-hook.py",
     "suffix": QUIET, "timeout": 5, "async": True, "since": "0.28.0"},
    {"event": "PostToolUse", "matcher": "*", "script": "work-activity-hook.py",
     "suffix": QUIET, "timeout": 5, "async": True, "since": "0.28.0"},
    {"event": "PostToolUseFailure", "matcher": "*", "script": "work-activity-hook.py",
     "suffix": QUIET, "timeout": 5, "async": True, "since": "0.28.0"},
    {"event": "Stop", "matcher": None, "script": "work-activity-hook.py",
     "suffix": QUIET, "timeout": 5, "async": True, "since": "0.28.0",
     "note": "records each session's tool calls for the automatic activity row;\n"
             "  async, never blocks a tool call; CLAUDE_USAGE_PROGRESS_AUTO=0 turns it off"},
)

# Installs that predate the ledger: every hook older than this was offered by
# install.sh when the person installed, so one that is missing now was most
# likely taken out on purpose, and the updater leaves it out. Hooks from this
# version on are the ones an older updater could download but not wire.
LEDGER_SEED_FROM = "0.28.0"

STATUSLINE_SCRIPT = "statusline.py"
LEDGER_NAME = "claude-quota-gauge-wiring.json"
LOCK_NAME = ".claude-quota-gauge-wiring.lock"
VERSION_MARKER_NAME = "claude-quota-gauge-version"


def key(entry):
    return f"{entry['event']}:{entry['script']}"


def _vtuple(v):
    try:
        return tuple(int(p) for p in str(v).strip().split("."))
    except ValueError:
        return ()


def _runs_script(command, script):
    """True when a hook command runs `script`, written any way: a bare path,
    ~ or $HOME, an absolute path, after an interpreter or with a trailing
    redirect. Matching on the script's file name is what keeps a second run
    from adding a hook the person wired by hand under another path."""
    for word in str(command or "").replace('"', " ").replace("'", " ").split():
        if os.path.basename(word) == script:
            return True
    return False


def _present(hooks, entry):
    return any(_runs_script(h.get("command"), entry["script"])
               for group in hooks.get(entry["event"], []) if isinstance(group, dict)
               for h in group.get("hooks", []) if isinstance(h, dict))


def _command(scripts_dir, script):
    return f"python3 {os.path.join(scripts_dir, script)}"


def _hook_group(entry, scripts_dir):
    hook = {"type": "command", "command": _command(scripts_dir, entry["script"]) + entry["suffix"],
            "timeout": entry["timeout"]}
    if entry["async"]:
        hook["async"] = True
    group = {"hooks": [hook]}
    if entry["matcher"]:
        group = dict({"matcher": entry["matcher"]}, **group)
    return group


def _read_version(claude_dir):
    try:
        with open(os.path.join(claude_dir, VERSION_MARKER_NAME)) as f:
            return f.read().strip() or "unknown"
    except OSError:
        return "unknown"


def _load_ledger(path):
    try:
        with open(path) as f:
            data = json.load(f)
        return set(data.get("known", [])) if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _atomic_write_json(path, data):
    real = os.path.realpath(path)
    tmp = f"{real}.wire-tmp-{os.getpid()}"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    try:
        os.chmod(tmp, os.stat(real).st_mode & 0o777)
    except OSError:
        pass
    os.replace(tmp, real)


class Added(list):
    """What a run added, one dict per hook (event, matcher, script, command),
    plus `statusline` (a line saying what changed there, or None) and
    `backup` (the backup written or already in place for this version)."""
    statusline = None
    backup = None


def _statusline_change(settings, scripts_dir):
    """install.sh's status line rules, unchanged from earlier versions: set
    it when unset, move our own earlier refreshInterval default (60) or none
    to 2 seconds, upgrade the pre-0.9.0 default; any other command is the
    person's choice and stays."""
    command = _command(scripts_dir, STATUSLINE_SCRIPT)
    current = settings.get("statusLine")
    existing = current.get("command") if isinstance(current, dict) else None
    if not existing:
        settings["statusLine"] = {"type": "command", "command": command, "refreshInterval": 2}
        return f"set statusLine to {command}"
    if _runs_script(existing, STATUSLINE_SCRIPT):
        if current.get("refreshInterval") in (None, 60):
            current["refreshInterval"] = 2
            return "statusLine already points here; set its refreshInterval to 2 seconds"
        return None
    if _runs_script(existing, "usage-statusline.py"):
        current["command"] = command
        return "upgraded statusLine to the combined bar (quota + workload gauge)"
    return None


def wire(settings_path, dry_run=False, *, scripts_dir=None, version=None,
         statusline=False, respect_removals=False):
    """Adds every hook in HOOKS that settings.json lacks and returns what it
    added (an Added list). `statusline=True` also applies install.sh's status
    line rules. `respect_removals=True` (the updater) skips any hook the
    ledger has seen before, so one the person took out stays out. With
    `dry_run` it reports what it would add and writes nothing. Raises
    ValueError when settings.json exists but is not a JSON object, having
    changed nothing."""
    settings_path = os.path.expanduser(settings_path)
    claude_dir = os.path.dirname(os.path.abspath(settings_path))
    scripts_dir = scripts_dir or os.path.join(claude_dir, "scripts")
    version = version or _read_version(claude_dir)
    ledger_path = os.path.join(claude_dir, LEDGER_NAME)

    lock = None
    if not dry_run:
        os.makedirs(claude_dir, exist_ok=True)
        if fcntl:
            lock = open(os.path.join(claude_dir, LOCK_NAME), "a")
            fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        settings = {}
        if os.path.exists(settings_path):
            with open(settings_path) as f:
                text = f.read()
            if text.strip():
                settings = json.loads(text)  # ValueError on a broken file: nothing is written
            if not isinstance(settings, dict):
                raise ValueError(f"{settings_path} is not a JSON object")
        hooks = settings.get("hooks")
        if hooks is None:
            hooks = {}
        if not isinstance(hooks, dict):
            raise ValueError(f"{settings_path}: \"hooks\" is not a JSON object")

        known = _load_ledger(ledger_path)
        seeding = known is None
        known = set() if known is None else known
        present_before = {key(e) for e in HOOKS if _present(hooks, e)}

        added = Added()
        for entry in HOOKS:
            k = key(entry)
            if _present(hooks, entry):
                continue
            if respect_removals:
                if k in known:
                    continue  # wired once and since taken out: the person's choice
                if seeding and _vtuple(entry["since"]) < _vtuple(LEDGER_SEED_FROM):
                    continue
            hooks.setdefault(entry["event"], []).append(_hook_group(entry, scripts_dir))
            added.append({"event": entry["event"], "matcher": entry["matcher"], "script": entry["script"],
                          "command": _command(scripts_dir, entry["script"]), "note": entry.get("note")})

        if statusline:
            added.statusline = _statusline_change(settings, scripts_dir)

        changed = bool(added) or bool(added.statusline)
        backup = f"{settings_path}.pre-{version}.bak"
        if dry_run:
            if changed:
                added.backup = backup
            return added

        if changed:
            if os.path.exists(settings_path) and not os.path.exists(backup):
                with open(settings_path) as src, open(backup, "w") as dst:
                    dst.write(src.read())
            added.backup = backup if os.path.exists(backup) else None
            if added:
                settings["hooks"] = hooks
            _atomic_write_json(settings_path, settings)

        # Record everything now in place, plus (on an install that predates
        # the ledger) the older hooks that were left out on purpose above.
        new_known = known | present_before | {f"{a['event']}:{a['script']}" for a in added}
        if respect_removals and seeding:
            new_known |= {key(e) for e in HOOKS if _vtuple(e["since"]) < _vtuple(LEDGER_SEED_FROM)}
        if new_known != known or seeding:
            try:
                _atomic_write_json(ledger_path, {"known": sorted(new_known), "version": version})
            except OSError:
                pass
        return added
    finally:
        if lock:
            lock.close()


def summary(added):
    """One sentence fragment naming what was wired, grouped by script:
    'PostToolUse hook work-activity-hook.py' or
    'work-activity-hook.py on UserPromptSubmit, PreToolUse and Stop'."""
    by_script = {}
    for a in added:
        by_script.setdefault(a["script"], []).append(a["event"])
    parts = []
    for script, events in by_script.items():
        if len(events) == 1:
            parts.append(f"{events[0]} hook {script}")
        else:
            parts.append(f"{script} on {', '.join(events[:-1])} and {events[-1]}")
    return "; ".join(parts)


def main(argv=None):
    import argparse
    p = argparse.ArgumentParser(description="Wire claude-quota-gauge into settings.json (adds only).")
    p.add_argument("--settings", default="~/.claude/settings.json")
    p.add_argument("--scripts-dir", default=None)
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)
    settings_path = os.path.expanduser(args.settings)

    # install.sh has always left a plain settings.json.bak from each run;
    # that stays, next to the once-per-version backup wire() keeps.
    if not args.dry_run and os.path.exists(settings_path):
        try:
            backup = settings_path + ".bak"
            if os.path.exists(backup):
                # An earlier run's backup is someone's way back; keep it and
                # date this one instead of writing over it (0.32.0).
                from datetime import datetime as _dt
                backup = f"{settings_path}.bak-{_dt.now().strftime('%Y-%m-%d-%H%M%S')}"
            with open(settings_path) as src, open(backup, "w") as dst:
                dst.write(src.read())
            print(f"  backed up existing settings to {backup}")
        except OSError as e:
            print(f"  could not back up {settings_path} ({e}); left it unchanged")
            return 1
    try:
        added = wire(settings_path, args.dry_run, scripts_dir=args.scripts_dir and
                     os.path.expanduser(args.scripts_dir), statusline=True)
    except ValueError as e:
        print(f"  {settings_path} could not be read as JSON ({e}); left it unchanged.")
        print("  Fix the file, then run ./install.sh again.")
        return 1

    if added.statusline:
        print(f"  {added.statusline}")
    else:
        sl = {}
        try:
            with open(settings_path) as f:
                sl = (json.load(f).get("statusLine") or {})
        except (OSError, ValueError):
            pass
        if sl.get("command") and not _runs_script(sl["command"], STATUSLINE_SCRIPT):
            cmd = _command(args.scripts_dir or os.path.join(os.path.dirname(settings_path), "scripts"),
                           STATUSLINE_SCRIPT)
            print(f"  statusLine already set to something else ({sl['command']!r}) -- left it alone.")
            print(f"    Add this yourself if you want ours: {{\"type\": \"command\", \"command\": \"{cmd}\", \"refreshInterval\": 2}}")
        else:
            print("  statusLine already points here, left it unchanged")
    for a in added:
        where = f"{a['event']} hook" + (f" (matcher: {a['matcher']})" if a["matcher"] else "")
        print(f"  added {where}: {a['command']}")
        if a.get("note"):
            print(f"  ({a['note']})")
    if not added:
        print("  every hook already present, left the hooks unchanged")
    if added.backup and (added or added.statusline):
        print(f"  first change for this version: settings saved to {added.backup}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

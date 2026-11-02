#!/usr/bin/env python3
"""Records what a session is doing, for the status line's automatic activity
row (0.28.0): when a turn starts using tools, how many tool calls have run,
which tool is running or ran last, and when anything last moved. The status
line draws that as its third row whenever the session has no work progress
bar of its own (bin/work-progress.py), so every session shows how its work
is going without anyone setting anything up. A bar a session sets still
wins over this row.

One script for four hook events, each wired async so it never holds up a
tool call or a prompt:

  UserPromptSubmit  a new turn: the next tool call starts a new run
  PreToolUse        a tool is starting (shown as the tool in flight)
  PostToolUse       a tool finished (counted; shown as the last tool)
  Stop              the turn ended: the run is marked done

State is ~/.claude/scripts/work-activity-<session>.json, next to the work
progress bars, written atomically under a lock (parallel tool calls fire
their hooks at the same moment, and every one must count). It reads only
the hook payload on stdin and the gauge's own env file, imports nothing
beyond the standard library, and fails silent: any error leaves the file as
it was and exits 0. CLAUDE_USAGE_PROGRESS_AUTO=0 turns it off.

Since 0.30.0 it also records the git repo the session last worked in: the
work tree holding the file an Edit, Write or NotebookEdit touched, or the
directory a Bash command changed into (`cd <dir>`, `git -C <dir>`), else the
hook's working directory. With no bar showing, the status line names that
repo's newest commit as the current work (work_derived_view() in
usage_common.py). Finding it is a few stat() calls; git never runs here.
"""
import json
import os
import re
import sys
import time

try:
    import fcntl
except ImportError:  # Windows: writes stay atomic, only the cross-process lock is lost
    fcntl = None

DIR = os.path.expanduser("~/.claude/scripts")
LOCK_PATH = os.path.join(DIR, ".work-activity.lock")
ENV_PATH = os.path.expanduser("~/.claude/claude-quota-gauge.env")
SESSION_RE = re.compile(r"[^A-Za-z0-9_-]")
MAX_PAYLOAD = 1 << 20  # a tool payload can carry a whole file; only its first fields matter
MAX_IN_FLIGHT = 16  # parallel tool calls; older entries are dropped
MAX_DONE_IDS = 32  # finished ids, so a Pre that lands after its Post is ignored
WRITING_TOOLS = ("Edit", "MultiEdit", "Write", "NotebookEdit")
# The first `cd <dir>` or `git -C <dir>` in a shell command: where it works.
CD_RE = re.compile(r"""(?:^|[;&|(])\s*(?:cd|pushd)\s+("[^"]+"|'[^']+'|[^\s;&|)]+)"""
                   r"""|\bgit\s+-C\s+("[^"]+"|'[^']+'|[^\s;&|)]+)""")


def turned_off():
    """CLAUDE_USAGE_PROGRESS_AUTO=0, from the environment or the env file
    (hooks don't see the shell profile, same as every other script here)."""
    value = os.environ.get("CLAUDE_USAGE_PROGRESS_AUTO")
    if value is None:
        try:
            with open(ENV_PATH) as f:
                for line in f:
                    key, sep, val = line.strip().partition("=")
                    if sep and key.strip() == "CLAUDE_USAGE_PROGRESS_AUTO":
                        value = val
        except OSError:
            pass
    return (value or "").strip() == "0"


def read_payload():
    data = sys.stdin.read(MAX_PAYLOAD)
    try:
        payload = json.loads(data)
    except ValueError:
        # Cut off inside a huge tool payload: the fields needed come first
        # in practice, but a cut document doesn't parse, so take them by hand.
        payload = {}
        for key in ("session_id", "hook_event_name", "tool_name", "tool_use_id", "transcript_path"):
            m = re.search(r'"%s"\s*:\s*"((?:[^"\\]|\\.)*)"' % key, data)
            if m:
                payload[key] = m.group(1)
    return payload if isinstance(payload, dict) else {}


def repo_of(path, cwd=None):
    """The top of the git work tree holding `path` (relative paths from
    `cwd`), or None. Walks up with stat() calls only."""
    if not isinstance(path, str) or not path.strip():
        return None
    path = os.path.expanduser(path.strip().strip("'\""))
    if not os.path.isabs(path):
        if not isinstance(cwd, str) or not os.path.isabs(cwd):
            return None
        path = os.path.join(cwd, path)
    path = os.path.normpath(path)
    if not os.path.isdir(path):
        path = os.path.dirname(path)
    for _ in range(64):
        if os.path.exists(os.path.join(path, ".git")):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent
    return None


def working_repo(payload):
    """The repo this tool call worked in, or None: the file a writing tool
    touched, else where a Bash command changed into, else the hook's own
    working directory (Bash only; reading a file is not working in it)."""
    tool = payload.get("tool_name")
    tool_input = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else None
    candidates = []
    if tool in WRITING_TOOLS:
        candidates += [tool_input.get("file_path"), tool_input.get("notebook_path")]
    elif tool == "Bash" and isinstance(tool_input.get("command"), str):
        m = CD_RE.search(tool_input["command"][:4096])
        if m:
            candidates.append(m.group(1) or m.group(2))
        candidates.append(cwd)
    for candidate in candidates:
        top = repo_of(candidate, cwd)
        if top:
            return top
    return None


def new_run(rec, now):
    rec.update({"started_at": now, "calls": 0, "in_flight": {}, "stopped_at": None,
                "last_tool": None, "last_tool_at": None, "done_ids": []})


def apply(event, rec, payload, now):
    """Changes `rec` for one hook event. Returns False when there is
    nothing to write."""
    tool = payload.get("tool_name")
    tool = tool if isinstance(tool, str) and tool else None
    use_id = payload.get("tool_use_id")
    use_id = use_id if isinstance(use_id, str) and use_id else None
    running = rec.get("started_at") and not rec.get("stopped_at")

    if event == "UserPromptSubmit":
        rec.update({"started_at": None, "calls": 0, "in_flight": {}, "stopped_at": None,
                    "last_tool": None, "last_tool_at": None, "done_ids": [], "prompt_at": now})
    elif event == "PreToolUse":
        if not running:
            new_run(rec, now)
        if use_id not in (rec.get("done_ids") or []):
            flight = rec.get("in_flight") or {}
            flight[use_id or f"t{now:.6f}"] = [tool or "tool", now]
            if len(flight) > MAX_IN_FLIGHT:
                flight = dict(sorted(flight.items(), key=lambda kv: kv[1][1])[-MAX_IN_FLIGHT:])
            rec["in_flight"] = flight
    elif event in ("PostToolUse", "PostToolUseFailure"):
        if not running:
            new_run(rec, now)
        rec["calls"] = int(rec.get("calls") or 0) + 1
        rec["last_tool"], rec["last_tool_at"] = tool or "tool", now
        flight = rec.get("in_flight") or {}
        if use_id and use_id in flight:
            flight.pop(use_id)
        elif not use_id:
            same = [k for k, v in flight.items() if v[0] == (tool or "tool")]
            if same:
                flight.pop(min(same, key=lambda k: flight[k][1]))
        rec["in_flight"] = flight
        if use_id:
            rec["done_ids"] = ((rec.get("done_ids") or []) + [use_id])[-MAX_DONE_IDS:]
    elif event == "Stop":
        if not running:
            return False
        rec["stopped_at"], rec["in_flight"] = now, {}
    else:
        return False
    rec["updated_at"] = now
    return True


def main():
    if turned_off():
        return
    payload = read_payload()
    raw_sid = payload.get("session_id")
    sid = SESSION_RE.sub("", str(raw_sid or ""))[:80]
    event = payload.get("hook_event_name") or (sys.argv[1] if len(sys.argv) > 1 else "")
    if not sid or not event:
        return
    now = time.time()
    path = os.path.join(DIR, f"work-activity-{sid}.json")
    os.makedirs(DIR, exist_ok=True)
    lock = open(LOCK_PATH, "a")
    try:
        if fcntl:
            fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            with open(path, encoding="utf-8") as f:
                rec = json.load(f)
            if not isinstance(rec, dict) or rec.get("session") != raw_sid:
                rec = {}
        except (OSError, ValueError):
            rec = {}
        rec["session"] = raw_sid
        transcript = payload.get("transcript_path")
        if isinstance(transcript, str) and transcript.endswith(".jsonl"):
            rec["transcript"] = transcript
        if not apply(event, rec, payload, now):
            return
        if event in ("PreToolUse", "PostToolUse"):
            try:
                repo = working_repo(payload)
            except Exception:
                repo = None
            if repo:
                rec["repo"], rec["repo_at"] = repo, now
        # A temp file of this process's own, then a rename: a redraw sees
        # the old record or the new one, never half of one.
        tmp = os.path.join(DIR, f".work-activity-{sid}-{os.getpid()}.tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(rec, f, ensure_ascii=False)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
    finally:
        lock.close()  # closing releases the lock


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)

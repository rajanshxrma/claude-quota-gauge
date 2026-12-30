#!/usr/bin/env python3
"""The real per-model weekly numbers (0.32.0), read the way Claude Code's own
/usage screen reads them: GET https://api.anthropic.com/api/oauth/usage with
the OAuth token Claude Code already holds for this machine. This is the
number the gauge used to estimate from local token counts (and could only
estimate, because rate_limits never carried it): the response names every
weekly pool the account has, the shared one and each model-scoped one,
with its own real percentage and reset time.

    usage-oauth-pull.py            refresh ~/.claude/scripts/usage-oauth.json if older than 5 min
    usage-oauth-pull.py --force    refresh now
    usage-oauth-pull.py --json     print the pools as JSON (refreshing first if stale)

What it keeps:
  - The token is read from where Claude Code stores it (the macOS keychain
    item "Claude Code-credentials", or ~/.claude/.credentials.json), used for
    one request inside this process, and never written, printed or logged.
    Only percentages, reset times, the scoped pools' share of the weekly
    budget and the names of limits land in usage-oauth.json.
  - One request at most every REFRESH_S seconds, never on a render's
    critical path: the status line starts this detached when the file is
    stale and keeps reading the last file it has.
  - Any failure (no token, offline, a 401, a changed response) leaves the
    previous file in place and exits 0, so the gauge falls back to the
    local estimate exactly as before 0.32.0.
  - CLAUDE_USAGE_OAUTH_PULL=0 turns the pull off entirely (the gauge then
    estimates, as it did before); the test suite sets it so no test ever
    reaches the network or the keychain.
  - Each fresh read also anchors the local estimate (usage-calibrate-fable.py)
    when the two have drifted apart by 3 points or more or the anchor is
    older than 6 hours, so the fallback stays accurate for the next outage.
"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPTS)
from usage_common import load_env_file  # noqa: E402

load_env_file()

OUT = os.path.join(SCRIPTS, "usage-oauth.json")
CAL_PATH = os.path.join(SCRIPTS, "usage-fable-calibration.json")
CALIBRATE = os.path.join(SCRIPTS, "usage-calibrate-fable.py")
URL = "https://api.anthropic.com/api/oauth/usage"
REFRESH_S = 300
ANCHOR_DRIFT_PTS = 3.0
ANCHOR_MAX_AGE_S = 6 * 3600
TRACK_MODEL = os.environ.get("CLAUDE_USAGE_TRACK_MODEL", "fable")


def enabled():
    return os.environ.get("CLAUDE_USAGE_OAUTH_PULL", "1").strip() not in ("0", "false", "no", "off")


def _token():
    """The OAuth access token Claude Code keeps for this user, or None. Read
    in-process and returned to one caller; never surfaces anywhere else."""
    raw = None
    if sys.platform == "darwin":
        try:
            r = subprocess.run(["security", "find-generic-password", "-s", "Claude Code-credentials", "-w"],
                               capture_output=True, text=True, timeout=5)
            if r.returncode == 0:
                raw = r.stdout.strip()
        except Exception:
            raw = None
    if not raw:
        try:
            with open(os.path.expanduser("~/.claude/.credentials.json")) as f:
                raw = f.read()
        except OSError:
            return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    oauth = data.get("claudeAiOauth") or {}
    return oauth.get("accessToken") or None


def fetch(token):
    """One GET; the parsed JSON. CLAUDE_USAGE_OAUTH_FIXTURE=<file> reads a
    saved response instead, for tests."""
    fixture = os.environ.get("CLAUDE_USAGE_OAUTH_FIXTURE")
    if fixture:
        with open(fixture) as f:
            return json.load(f)
    req = urllib.request.Request(URL, headers={
        "Authorization": f"Bearer {token}",
        "anthropic-beta": "oauth-2025-04-20",
        "Accept": "application/json",
        "User-Agent": "claude-quota-gauge",
    })
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _epoch(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    try:
        return int(datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def _pct(value):
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def pools_from(payload):
    """{pool: {...}} for every pool the response carries.

    The response has two shapes side by side and this reads both:
      - `limits`: a list, one entry per active limit, `kind` weekly_all (the
        shared weekly pool), session (the 5-hour one) or weekly_scoped (one
        model's own pool, named in scope.model.display_name), each with
        percent, severity, resets_at.
        A scoped entry's share of the whole weekly budget is in
        weekly_scoped_shares, matched by limit_index.
      - the older flat objects (five_hour, seven_day, seven_day_opus, ...),
        each {utilization, resets_at}, mostly null today but read when set.
    Shared pools are keyed five_hour / seven_day; a model's pool is keyed by
    its display name in lower case (e.g. "fable"). Every entry has pct,
    resets_at (epoch or None), severity and display_name; a scoped entry
    also has share {used_of_weekly, allowance_of_weekly} when reported."""
    out = {}
    if not isinstance(payload, dict):
        return out
    flat = {"five_hour": "five_hour", "seven_day": "seven_day"}
    for name, key in flat.items():
        v = payload.get(name)
        if isinstance(v, dict) and v.get("utilization") is not None:
            pct = _pct(v.get("utilization"))
            if pct is not None:
                out[key] = {"pct": pct, "resets_at": _epoch(v.get("resets_at")),
                            "severity": None, "display_name": key}
    for name, v in payload.items():
        if not (isinstance(name, str) and name.startswith("seven_day_") and isinstance(v, dict)):
            continue
        pct = _pct(v.get("utilization"))
        if pct is None:
            continue
        label = name[len("seven_day_"):]
        out[label] = {"pct": pct, "resets_at": _epoch(v.get("resets_at")),
                      "severity": None, "display_name": label}
    shares = {}
    for s in payload.get("weekly_scoped_shares") or []:
        if isinstance(s, dict) and s.get("limit_index") is not None:
            shares[s["limit_index"]] = {"used_of_weekly": _pct(s.get("used_percent_of_weekly")),
                                        "allowance_of_weekly": _pct(s.get("allowance_percent_of_weekly"))}
    for idx, lim in enumerate(payload.get("limits") or []):
        if not isinstance(lim, dict):
            continue
        pct = _pct(lim.get("percent"))
        if pct is None:
            continue
        kind = lim.get("kind")
        entry = {"pct": pct, "resets_at": _epoch(lim.get("resets_at")),
                 "severity": lim.get("severity"), "display_name": None}
        if kind == "weekly_all":
            entry["display_name"] = "seven_day"
            out["seven_day"] = entry
        elif kind == "weekly_scoped":
            model = ((lim.get("scope") or {}).get("model") or {})
            label = model.get("display_name") or model.get("id")
            if not label:
                continue
            entry["display_name"] = str(label)
            entry["share"] = shares.get(idx)
            out[str(label).lower()] = entry
        elif kind in ("session", "five_hour"):
            entry["display_name"] = "five_hour"
            out["five_hour"] = entry
    return out


def unread_limits(payload):
    """The kinds in `limits` that pools_from does not know. Without this a
    renamed limit looks the same as one the account no longer has."""
    known = ("weekly_all", "weekly_scoped", "session", "five_hour")
    return sorted({str(lim["kind"]) for lim in payload.get("limits") or []
                   if isinstance(lim, dict) and lim.get("kind") and lim["kind"] not in known})


def load():
    try:
        with open(OUT) as f:
            data = json.load(f)
        return data if isinstance(data, dict) and isinstance(data.get("pools"), dict) else None
    except (OSError, ValueError):
        return None


def tracked_pool(pools, tracked=TRACK_MODEL):
    """The tracked model's own pool, matched the way the rest of the tool
    matches models: by substring, case-insensitively."""
    want = (tracked or "").lower()
    if not want:
        return None
    for key, entry in pools.items():
        if key in ("five_hour", "seven_day"):
            continue
        if want in key or want in str(entry.get("display_name") or "").lower():
            return entry
    return None


def anchor_estimate(pool, now_ts):
    """Keeps the local estimate honest for the next outage: re-anchors it to
    the real reading when the two have drifted apart or the anchor is old.
    Runs the existing calibrate script (it also writes the live cache), in
    this background process, never on a render."""
    if not os.path.exists(CALIBRATE) or pool.get("pct") is None:
        return False
    need = True
    try:
        with open(CAL_PATH) as f:
            cal = json.load(f)
        age = now_ts - datetime.fromisoformat(cal["calibrated_at"]).timestamp()
        drift = abs(float(cal.get("pct", 0.0)) - float(pool["pct"]))
        need = drift >= ANCHOR_DRIFT_PTS or age >= ANCHOR_MAX_AGE_S
    except Exception:
        need = True
    if not need:
        return False
    try:
        subprocess.run([sys.executable, CALIBRATE, str(pool["pct"])],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=240)
        return True
    except Exception:
        return False


def refresh(force=False, anchor=True):
    """The current file, refreshed first when it is stale (or `force`)."""
    cur = load()
    if not enabled():
        return cur
    now_ts = time.time()
    if not force and cur and now_ts - cur.get("fetched_at", 0) < REFRESH_S:
        return cur
    token = None if os.environ.get("CLAUDE_USAGE_OAUTH_FIXTURE") else _token()
    if not token and not os.environ.get("CLAUDE_USAGE_OAUTH_FIXTURE"):
        return cur
    try:
        payload = fetch(token)
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError, OSError):
        return cur
    pools = pools_from(payload)
    if not pools:
        return cur
    data = {"fetched_at": now_ts, "pools": pools, "unread_limits": unread_limits(payload)}
    tmp = OUT + ".tmp"
    try:
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, OUT)
    except OSError:
        return cur
    if anchor:
        pool = tracked_pool(pools)
        if pool:
            anchor_estimate(pool, now_ts)
    return data


def main(argv):
    data = refresh(force="--force" in argv, anchor="--no-anchor" not in argv)
    if "--json" in argv:
        print(json.dumps(data or {}, indent=2))
    elif data:
        for name, v in data["pools"].items():
            share = v.get("share") or {}
            extra = ""
            if share.get("used_of_weekly") is not None:
                extra = f"  ({share['used_of_weekly']:g} of {share['allowance_of_weekly']:g} weekly points)"
            print(f"{name:<12} {v['pct']:6.1f}%  resets_at={v['resets_at']}{extra}")
        if data.get("unread_limits"):
            print("not read: " + ", ".join(data["unread_limits"]) + " (limits this version does not know)")
    else:
        print("no usage data (pull disabled, no token, offline, or an unexpected response)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

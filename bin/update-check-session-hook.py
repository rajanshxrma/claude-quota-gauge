#!/usr/bin/env python3
"""SessionStart hook: checks once a day whether a newer claude-quota-gauge
is available, so an install never silently drifts behind fixes shipped
upstream -- found live (2026-08-06): a real correctness bug (the Fable
weekly-estimate calibration overwriting its derived cap outright on every
read, instead of smoothing against history, letting one noisy sample swing
the displayed % by ~60%) sat fixed in one install for a while with no way
for any other install to learn about it short of manually re-cloning.

Two tiers, both no-ops unless a newer version actually exists:

  - Default: auto-apply. Downloads the tagged release named by VERSION on
    main (one archive, never a branch head), checks it, installs its
    bin/*.py and commands/*.md, and updates the local version marker. A
    VERSION with no matching tag is not a release and installs nothing. The
    replaced files are kept in ~/.claude/claude-quota-gauge-previous, and
    are put back by themselves if the new status line does not run. This is the
    tier every install gets for free, no config needed -- so a fix shipped
    upstream (like the Fable calibration bug above) reaches every existing
    clone within one day, not only the ones someone remembers to
    `git pull` by hand. Still always says what it did in the injected
    context -- auto-applying is never silent, on the same principle as
    everything else this tool surfaces ambiently: a background change to
    files that run with real permissions (hooks execute on every prompt)
    should never be invisible to the person running it.
  - Opt-out (CLAUDE_QUOTA_GAUGE_AUTO_UPDATE=0): notify only. Injects a
    one-line heads-up naming the current and available version and the
    exact update command -- never touches a file on disk.

Wiring (0.29.0): after an update, the freshly downloaded wire_settings.py
adds any hook the new version's table has and settings.json lacks, and at
every session start a local reconcile does the same for the installed
version (no network), so a release that adds a hook reaches every install
without a re-clone or a command: an older updater downloads the files, and
the first session after that wires them. Adds only, each hook once, a
backup first (settings.json.pre-<version>.bak), never a hook the person
took out, always said in the session context. CLAUDE_QUOTA_GAUGE_AUTO_WIRE=0
keeps updates to scripts only; CLAUDE_QUOTA_GAUGE_AUTO_UPDATE=0 wires
nothing. Only the pinned repo's own table is ever wired.

Deliberately NOT configurable which repo/branch this pulls from -- that's
a fixed constant below, not an env var, so a stray misconfigured env var
can never repoint this at an arbitrary untrusted source. If you fork this
project, change the constants in your fork; don't make them runtime-
configurable in yours either, for the same reason.

Every network call here has a short timeout and fails silent (no context
injected, nothing written) on any error -- an update check must never be
the reason a session start hangs or a hook errors out for someone whose
network is offline or flaky.
"""
import sys, os, io, json, shutil, subprocess, tarfile
from datetime import datetime, timezone, timedelta
from urllib.request import urlopen, Request
from urllib.error import URLError, HTTPError

REPO_OWNER = "rajanshxrma"
REPO_NAME = "claude-quota-gauge"
REPO_BRANCH = "main"
RAW_BASE = f"https://raw.githubusercontent.com/{REPO_OWNER}/{REPO_NAME}/{REPO_BRANCH}"
RELEASE_URL = f"https://github.com/{REPO_OWNER}/{REPO_NAME}/archive/refs/tags/v{{}}.tar.gz"
MAX_RELEASE_BYTES = 10_000_000

SCRIPTS = os.path.expanduser("~/.claude/scripts")
COMMANDS = os.path.expanduser("~/.claude/commands")
VERSION_MARKER = os.path.expanduser("~/.claude/claude-quota-gauge-version")
CHECK_STATE_PATH = os.path.join(SCRIPTS, "claude-quota-gauge-update-check.json")
PREVIOUS = os.path.expanduser("~/.claude/claude-quota-gauge-previous")
REQUIRED = ("statusline.py", "usage_common.py", "update-check-session-hook.py")
RETRY_HOURS = 1  # after a check that did not finish
NETWORK_TIMEOUT = 4  # seconds -- a session start should never visibly hang on this
SETTINGS_PATH = os.path.expanduser("~/.claude/settings.json")
ENV_PATHS = (os.path.expanduser("~/.claude/claude-quota-gauge.env"),
             os.path.expanduser("~/.claude/usage-calibrator.env"))


def _env(name, default):
    """A setting from the environment, else from the gauge's env file (hooks
    don't see the shell profile; 0.29.0, so the opt-outs written there are
    read here too)."""
    if name in os.environ:
        return os.environ[name]
    for path in ENV_PATHS:
        try:
            with open(path) as f:
                value = None
                for line in f:
                    k, sep, v = line.strip().partition("=")
                    if sep and not k.startswith("#") and k.strip() == name:
                        value = v.strip()
                return default if value is None else value
        except OSError:
            continue
    return default


CHECK_INTERVAL_HOURS = float(_env("CLAUDE_QUOTA_GAUGE_UPDATE_CHECK_HOURS", "24"))
AUTO_UPDATE = _env("CLAUDE_QUOTA_GAUGE_AUTO_UPDATE", "1").strip() != "0"
AUTO_WIRE = _env("CLAUDE_QUOTA_GAUGE_AUTO_WIRE", "1").strip() != "0"
UA = {"User-Agent": f"{REPO_NAME}-update-check"}


def _fetch_text(url):
    req = Request(url, headers=UA)
    with urlopen(req, timeout=NETWORK_TIMEOUT) as resp:
        return resp.read().decode("utf-8")


def _fetch_release(version):
    req = Request(RELEASE_URL.format(version), headers=UA)
    with urlopen(req, timeout=NETWORK_TIMEOUT) as resp:
        data = resp.read(MAX_RELEASE_BYTES + 1)
    if len(data) > MAX_RELEASE_BYTES:
        raise ValueError("release archive is larger than expected")
    return data


def _parse_version(v):
    try:
        return tuple(int(p) for p in v.strip().split("."))
    except Exception:
        return None


def _load_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default if default is not None else {}


def _should_check(state, now):
    last = state.get("last_checked_at")
    if not last:
        return True
    try:
        last_dt = datetime.fromisoformat(last)
    except Exception:
        return True
    return now - last_dt > timedelta(hours=CHECK_INTERVAL_HOURS)


def _read_release(data, version):
    """{path to install: content} from a release archive, or ValueError.
    Read in memory, never unpacked to disk, so a path inside the archive
    can't write anywhere."""
    dests = {"bin": (SCRIPTS, ".py"), "commands": (COMMANDS, ".md")}
    files, packed = {}, None
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar:
            parts = member.name.split("/")[1:]  # GitHub wraps it all in one folder
            if not member.isfile():
                continue
            if parts == ["VERSION"]:
                packed = tar.extractfile(member).read().decode("utf-8").strip()
            elif len(parts) == 2 and parts[0] in dests and parts[1].endswith(dests[parts[0]][1]):
                content = tar.extractfile(member).read()
                if not content.strip():
                    raise ValueError(f"{parts[0]}/{parts[1]} is empty")
                if parts[0] == "bin":
                    try:
                        compile(content, parts[1], "exec")
                    except SyntaxError as e:
                        raise ValueError(f"{parts[1]} does not compile here ({e.msg})")
                files[os.path.join(dests[parts[0]][0], parts[1])] = content
    if packed != version:
        raise ValueError(f"tag v{version} holds version {packed}")
    missing = [n for n in REQUIRED if os.path.join(SCRIPTS, n) not in files]
    if missing:
        raise ValueError(f"release is missing {', '.join(missing)}")
    return files


def _replace(path, content):
    tmp = path + ".update-tmp"
    with open(tmp, "wb") as f:
        f.write(content)
    os.chmod(tmp, 0o755)
    os.replace(tmp, path)


def _statusline_runs():
    try:
        return subprocess.run([sys.executable, os.path.join(SCRIPTS, "statusline.py")],
                              input=b"{}", capture_output=True, timeout=3).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _apply_update(version):
    """Installs the tagged release and returns the number of files, or None
    when VERSION is ahead of the tags (not released yet)."""
    try:
        data = _fetch_release(version)
    except HTTPError as e:
        if e.code == 404:
            return None
        raise
    files = _read_release(data, version)

    before = {}
    for path in files:
        if os.path.exists(path):
            with open(path, "rb") as f:
                before[path] = f.read()
    shutil.rmtree(PREVIOUS, ignore_errors=True)
    for path, content in before.items():
        kept = os.path.join(PREVIOUS, os.path.basename(os.path.dirname(path)), os.path.basename(path))
        os.makedirs(os.path.dirname(kept), exist_ok=True)
        with open(kept, "wb") as f:
            f.write(content)

    ran_before = _statusline_runs()
    try:
        for path, content in files.items():
            _replace(path, content)
        # A status line that already failed before the update proves nothing.
        if ran_before and not _statusline_runs():
            raise ValueError("the new status line did not run; the previous version was put back")
    except Exception:
        for path in files:
            if path in before:
                _replace(path, before[path])
            elif os.path.exists(path):
                os.remove(path)
        raise
    return len(files)


def _wire():
    """Adds the hooks the installed table has and settings.json lacks, using
    the wire_settings.py on disk (loaded fresh, so right after an update it
    is the new version's table). Returns a sentence for the session, or ""
    when nothing was added, wiring is off, or anything goes wrong."""
    if not (AUTO_UPDATE and AUTO_WIRE) or not os.path.exists(VERSION_MARKER):
        return ""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "claude_quota_gauge_wire_settings", os.path.join(SCRIPTS, "wire_settings.py"))
        ws = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ws)
        added = ws.wire(SETTINGS_PATH, scripts_dir=SCRIPTS, respect_removals=True)
    except Exception:
        return ""
    if not added:
        return ""
    home = os.path.expanduser("~")
    backup = (added.backup or "").replace(home, "~", 1)
    return (f"claude-quota-gauge wired {ws.summary(added)} into ~/.claude/settings.json"
            + (f" (backup {backup})" if backup else "")
            + "; hooks load at session start, so it takes effect in your next session. "
            "Set CLAUDE_QUOTA_GAUGE_AUTO_WIRE=0 in ~/.claude/claude-quota-gauge.env to keep "
            "updates to scripts only.")


def _record_check(when):
    try:
        with open(CHECK_STATE_PATH, "w") as f:
            json.dump({"last_checked_at": when.isoformat()}, f, indent=2)
    except OSError:
        pass


def _emit(context):
    if context:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": context}}))


def main():
    now = datetime.now(timezone.utc)
    state = _load_json(CHECK_STATE_PATH, {})

    # The reconcile, every session start and local only: a hook the
    # installed version expects that is not wired yet (an older updater
    # brought the files but could not wire them) is wired now.
    wired = _wire()

    if not _should_check(state, now):
        _emit(wired)
        return

    # Dated so that a check that never finishes (offline, or stopped by the
    # hook's own time limit) is tried again in an hour, not a day later and
    # not at every session start. A finished check records the real time.
    _record_check(now - timedelta(hours=max(CHECK_INTERVAL_HOURS - RETRY_HOURS, 0)))

    if not os.path.exists(VERSION_MARKER):
        return  # not installed via install.sh (or a pre-update-check install) -- nothing to compare against
    with open(VERSION_MARKER) as f:
        local_version = f.read().strip()

    try:
        remote_version = _fetch_text(f"{RAW_BASE}/VERSION").strip()
    except (URLError, HTTPError, TimeoutError, Exception):
        _emit(wired)
        return  # offline or GitHub unreachable -- silent miss, retried next interval

    local_t, remote_t = _parse_version(local_version), _parse_version(remote_version)
    if not local_t or not remote_t or remote_t <= local_t:
        _record_check(now)
        _emit(wired)
        return

    if AUTO_UPDATE:
        try:
            n = _apply_update(remote_version)
        except Exception as e:
            if isinstance(e, ValueError):  # a release refused is not worth asking hourly
                _record_check(now)
            context = (
                f"claude-quota-gauge {remote_version} is available (you're on "
                f"{local_version}) -- auto-update is on but the update failed "
                f"({e}). It tries again at the next check; to update now, cd "
                f"into your clone, `git pull`, then `./install.sh`."
            )
            _emit(" ".join(c for c in (wired, context) if c))
            return
        _record_check(now)
        if n is None:
            _emit(wired)
            return
        with open(VERSION_MARKER, "w") as f:
            f.write(remote_version)
        # The new version's own table, so a hook this release adds is wired
        # in the same run that downloaded it.
        wired_now = _wire()
        context = (
            f"claude-quota-gauge auto-updated {local_version} -> {remote_version} "
            f"({n} files, the previous ones are in ~/.claude/claude-quota-gauge-previous); what changed: "
            f"https://github.com/{REPO_OWNER}/{REPO_NAME}/blob/main/CHANGELOG.md. "
            f"Set CLAUDE_QUOTA_GAUGE_AUTO_UPDATE=0 in ~/.claude/claude-quota-gauge.env "
            f"for notify-only."
        )
        context = " ".join(c for c in (wired, context, wired_now) if c)
    else:
        _record_check(now)
        context = (
            f"claude-quota-gauge {remote_version} is available (you're on "
            f"{local_version}) -- auto-update is off (CLAUDE_QUOTA_GAUGE_AUTO_UPDATE=0). "
            f"Update: cd into your clone, `git pull`, then `./install.sh` -- or "
            f"unset/remove that line in ~/.claude/claude-quota-gauge.env to let "
            f"future updates apply automatically again."
        )

    context += _star_offer()
    _emit(context)


def _star_offer():
    """The star ask (0.27.0), once per machine: a line asking the session to
    put the question to the person, from gauge-star.py (local signals only,
    recorded so it is never offered twice). Empty on anything unexpected."""
    try:
        out = subprocess.run([sys.executable, os.path.join(SCRIPTS, "gauge-star.py"), "offer"],
                             capture_output=True, text=True, timeout=3).stdout.strip()
        return f" {out}" if out else ""
    except Exception:
        return ""


if __name__ == "__main__":
    main()

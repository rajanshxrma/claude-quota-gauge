#!/usr/bin/env python3
"""SessionStart hook: checks once a day whether a newer claude-quota-gauge
is available, so an install never silently drifts behind fixes shipped
upstream -- found live (2026-08-06): a real correctness bug (the Fable
weekly-estimate calibration overwriting its derived cap outright on every
read, instead of smoothing against history, letting one noisy sample swing
the displayed % by ~60%) sat fixed in one install for a while with no way
for any other install to learn about it short of manually re-cloning.

Two tiers, both no-ops unless a newer version actually exists:

  - Default: auto-apply. Downloads the latest published release (one archive
    of its tag, never a branch head), checks it, installs its bin/*.py and
    commands/*.md, and updates the local version marker. Work on main that
    is not released yet is never looked at, in either tier. The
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

Deliberately NOT configurable which repo this pulls from -- that's
a fixed constant below, not an env var, so a stray misconfigured env var
can never repoint this at an arbitrary untrusted source. If you fork this
project, change the constants in your fork; don't make them runtime-
configurable in yours either, for the same reason.

The check runs in its own process, outside the hook's 8 second limit: Claude
Code stops a hook that runs past its limit, and an update stopped that way
installed nothing, said nothing and waited another day. The hook waits a few
seconds for it, which is nearly always enough; when it is not, the update
finishes in the background and the next session is told. A check that never
finishes is tried again after an hour, and that retry is not waited for, so a
network that swallows requests costs one wait, not one every hour.

Every network call here has a timeout, and an unreachable GitHub is silent --
an update check must never be the reason a session start hangs or a hook
errors out for someone whose network is offline or flaky.
"""
import sys, os, io, json, shutil, subprocess, tarfile
from datetime import datetime, timezone, timedelta
from urllib.request import urlopen, Request

try:
    import fcntl
except ImportError:  # Windows: only the guard against two checks at once is lost
    fcntl = None

REPO_OWNER = "rajanshxrma"
REPO_NAME = "claude-quota-gauge"
LATEST_URL = f"https://github.com/{REPO_OWNER}/{REPO_NAME}/releases/latest"
RELEASE_URL = f"https://github.com/{REPO_OWNER}/{REPO_NAME}/archive/refs/tags/v{{}}.tar.gz"
MAX_RELEASE_BYTES = 10_000_000

SCRIPTS = os.path.expanduser("~/.claude/scripts")
COMMANDS = os.path.expanduser("~/.claude/commands")
VERSION_MARKER = os.path.expanduser("~/.claude/claude-quota-gauge-version")
CHECK_STATE_PATH = os.path.join(SCRIPTS, "claude-quota-gauge-update-check.json")
PREVIOUS = os.path.expanduser("~/.claude/claude-quota-gauge-previous")
IN_PROGRESS = os.path.join(PREVIOUS, "in-progress.json")  # {file: its old time, or null for a new file}
REQUIRED = ("statusline.py", "usage_common.py", "update-check-session-hook.py")
KEEP_MARK = b"claude-quota-gauge: keep"  # in an installed command: this one is mine
RETRY_HOURS = 1  # after a check that did not finish
MESSAGE_PATH = os.path.join(SCRIPTS, "claude-quota-gauge-update-message.txt")
NETWORK_TIMEOUT = 15  # seconds, in the detached check
HOOK_WAIT = 5  # seconds a session start waits for that check; the hook's own limit is 8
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


def _latest_release():
    """The published release's version, read from where GitHub redirects
    releases/latest (.../releases/tag/v1.2.3), or None when there is none.
    Drafts and prereleases are never "latest" there."""
    req = Request(LATEST_URL, headers=UA, method="HEAD")
    with urlopen(req, timeout=NETWORK_TIMEOUT) as resp:
        tag = resp.geturl().rsplit("/", 1)[-1]
    return tag[1:] if tag.startswith("v") else None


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


def _kept(path):
    """A command the person marked as their own. Commands only: a script held
    back while the ones it works with move on would break the status line."""
    try:
        with open(path, "rb") as f:
            return path.endswith(".md") and KEEP_MARK in f.read()
    except OSError:
        return False


def _replace(path, content, mtime_ns=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)  # no commands folder yet
    tmp = path + ".update-tmp"
    with open(tmp, "wb") as f:
        f.write(content)
    os.chmod(tmp, 0o755)
    if mtime_ns is not None:
        os.utime(tmp, ns=(mtime_ns, mtime_ns))
    os.replace(tmp, path)


def _pieces_that_run():
    """The scripts behind the status line that exit cleanly and print something,
    and whether the quota line has a percentage in it. Each is asked on its
    own, because statusline.py leaves out a piece that crashes and exits 0."""
    ran = set()
    for command in (("statusline.py",), ("usage-statusline.py",), ("workload-gauge.py", "--segment")):
        try:
            r = subprocess.run([sys.executable, os.path.join(SCRIPTS, command[0]), *command[1:]],
                               input=b"{}", capture_output=True, timeout=20)
            if r.returncode == 0 and r.stdout.strip():
                ran.add(command[0])
                if command[0] == "usage-statusline.py" and b"%" in r.stdout:
                    ran.add("quota percentage")
        except (OSError, subprocess.SubprocessError):
            pass
    return ran


def _previous(path):
    return os.path.join(PREVIOUS, os.path.basename(os.path.dirname(path)), os.path.basename(path))


def _put_back():
    """Undoes the update in progress, going on past a file that can't be
    written. Returns the names of those; the mark stays until there are none,
    so the next session tries again."""
    mtimes, failed = _load_json(IN_PROGRESS, {}), []
    for path, mtime_ns in mtimes.items():
        try:
            if mtime_ns is None:
                if os.path.exists(path):
                    os.remove(path)
            elif not os.path.exists(path) or os.stat(path).st_mtime_ns != mtime_ns:
                # With its old time too: Python tells bytecode apart by a
                # file's size and the second it was written, so a file put
                # back in the second the broken one was installed could keep
                # running the broken one's.
                with open(_previous(path), "rb") as f:
                    _replace(path, f.read(), mtime_ns)
        except OSError:
            failed.append(os.path.basename(path))
    if not failed:
        os.remove(IN_PROGRESS)
    return failed


def _put_back_message(failed):
    if not failed:
        return "the previous version was put back"
    return f"could not put back {', '.join(failed)}, copies are in ~/.claude/claude-quota-gauge-previous"


def _apply_update(version):
    """Installs the release and returns the number of files."""
    files = _read_release(_fetch_release(version), version)
    files = {path: content for path, content in files.items() if not _kept(path)}

    shutil.rmtree(PREVIOUS, ignore_errors=True)
    os.makedirs(PREVIOUS)
    mtimes = {}
    for path in files:
        mtimes[path] = os.stat(path).st_mtime_ns if os.path.exists(path) else None
        if mtimes[path] is not None:
            os.makedirs(os.path.dirname(_previous(path)), exist_ok=True)
            shutil.copyfile(path, _previous(path))

    ran_before = _pieces_that_run()
    # From here until the mark is gone, a process that dies leaves an untried
    # version installed, and the next session start puts the old one back.
    with open(IN_PROGRESS + ".tmp", "w") as f:
        json.dump(mtimes, f)
    os.replace(IN_PROGRESS + ".tmp", IN_PROGRESS)
    try:
        for path, content in files.items():
            _replace(path, content)
        # A piece that already failed before the update proves nothing.
        broken = ran_before - _pieces_that_run()
        if broken:
            raise ValueError(f"the new {', '.join(sorted(broken))} did not run")
    except Exception as e:
        said = f"{e}; {_put_back_message(_put_back())}"
        raise (ValueError if isinstance(e, ValueError) else OSError)(said)
    os.remove(IN_PROGRESS)
    return len(files)


def _wire():
    """Adds the hooks the installed table has and settings.json lacks, using
    the wire_settings.py on disk (loaded fresh, so right after an update it
    is the new version's table). Returns a sentence for the session, or ""
    when nothing was added, wiring is off, or anything goes wrong."""
    if not (AUTO_UPDATE and AUTO_WIRE) or not os.path.exists(VERSION_MARKER) or os.path.exists(IN_PROGRESS):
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


def _record_check(when, **extra):
    try:
        with open(CHECK_STATE_PATH, "w") as f:
            json.dump({"last_checked_at": when.isoformat(), **extra}, f, indent=2)
    except OSError:
        pass


def _emit(context):
    if context:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": context}}))


def _take_message():
    """What a finished check left to say, once."""
    mine = f"{MESSAGE_PATH}.{os.getpid()}"
    try:
        os.replace(MESSAGE_PATH, mine)  # renamed first, so two sessions can't both say it
        with open(mine) as f:
            text = f.read()
        os.remove(mine)
        return text
    except OSError:
        return ""


def _start_check(wait):
    """Runs this file with --check in its own session, so stopping the hook
    does not stop it, and gives it `wait` seconds to finish."""
    try:
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "--check"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True).wait(timeout=wait)
    except (OSError, subprocess.SubprocessError):
        pass


def check():
    """The detached half: looks for a release, applies it, and leaves the
    message for the hook that is waiting or for the next session."""
    with open(CHECK_STATE_PATH + ".lock", "a") as lock:
        if fcntl:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return  # another session's check is still running
        message, failed = "", []
        if os.path.exists(IN_PROGRESS):  # nobody holds the lock, so whoever began it is gone
            failed = _put_back()
            message = f"claude-quota-gauge: an update was cut short; {_put_back_message(failed)}. "
        # Without the mark main() left, a check that ended while this one was
        # starting has already done the work.
        if not failed and _load_json(CHECK_STATE_PATH, {}).get("unfinished"):
            message += _check_for_update()
        if message:
            tmp = MESSAGE_PATH + ".tmp"
            with open(tmp, "w") as f:
                f.write(message)
            os.replace(tmp, MESSAGE_PATH)


def _check_for_update():
    now = datetime.now(timezone.utc)
    with open(VERSION_MARKER) as f:
        local_version = f.read().strip()
    try:
        remote_version = _latest_release()
    except Exception:
        return ""  # offline or GitHub unreachable -- silent miss, retried in an hour

    local_t, remote_t = _parse_version(local_version), _parse_version(remote_version or "")
    if not local_t or not remote_t or remote_t <= local_t:
        _record_check(now)
        return ""

    if AUTO_UPDATE:
        try:
            n = _apply_update(remote_version)
        except Exception as e:
            if isinstance(e, ValueError):  # a release refused is not worth asking hourly
                _record_check(now)
            return (
                f"claude-quota-gauge {remote_version} is available (you're on "
                f"{local_version}) -- auto-update is on but the update failed "
                f"({e}). It tries again at the next check; to update now, cd "
                f"into your clone, `git pull`, then `./install.sh`."
            )
        _record_check(now)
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
        context = " ".join(c for c in (context, wired_now) if c)
    else:
        _record_check(now)
        context = (
            f"claude-quota-gauge {remote_version} is available (you're on "
            f"{local_version}) -- auto-update is off (CLAUDE_QUOTA_GAUGE_AUTO_UPDATE=0). "
            f"Update: cd into your clone, `git pull`, then `./install.sh` -- or "
            f"unset/remove that line in ~/.claude/claude-quota-gauge.env to let "
            f"future updates apply automatically again."
        )
    return context + _star_offer()


def main():
    now = datetime.now(timezone.utc)

    # The reconcile, every session start and local only: a hook the
    # installed version expects that is not wired yet (an older updater
    # brought the files but could not wire them) is wired now.
    said = [_wire(), _take_message()]

    # No version marker means it was not installed by install.sh, so there is
    # nothing to compare against.
    state = _load_json(CHECK_STATE_PATH, {})
    due = _should_check(state, now)
    if os.path.exists(VERSION_MARKER) and (due or os.path.exists(IN_PROGRESS)):
        # Dated so that a check that never finishes is tried again in an
        # hour, not a day later and not at every session start. A finished
        # check records the real time.
        if due:
            _record_check(now - timedelta(hours=max(CHECK_INTERVAL_HOURS - RETRY_HOURS, 0)), unfinished=True)
        _start_check(0 if state.get("unfinished") else HOOK_WAIT)
        said.append(_take_message())
    _emit(" ".join(s for s in said if s))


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
    check() if "--check" in sys.argv[1:] else main()

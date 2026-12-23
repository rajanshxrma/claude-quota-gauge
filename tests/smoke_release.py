#!/usr/bin/env python3
"""End-to-end check of the commit at HEAD, the way a person's Mac runs it.

    python3 tests/smoke_release.py

Installs with the real install.sh into a throwaway HOME, runs the status line
and hooks exactly as settings.json calls them, updates to HEAD from earlier
versions with those versions' own updaters, and feeds HEAD's updater releases
that are broken on purpose. GitHub is replaced by a local folder (see
fake_github/). The release workflow runs this on every push and publishes
nothing unless it passes.
"""
import glob
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 0.33.0, the last version whose updater installs the head of main. Everyone
# still on 0.17.0 to 0.33.0 arrives through that path.
LAST_FROM_MAIN = "b6c97e62613ba298d5659703336588964a05e16d"
UPDATE_HOOK = "update-check-session-hook.py"
SESSION = "11111111-2222-3333-4444-555555555555"
PAYLOAD = {
    "session_id": SESSION, "cwd": "/", "version": "2.1.300",
    "model": {"id": "claude-test", "display_name": "Test"},
    "rate_limits": {"five_hour": {"used_percentage": 37, "resets_at": 4102444800},
                    "seven_day": {"used_percentage": 61, "resets_at": 4102444800}},
}
# Every shipped script run directly: arguments, what stdout must match, and a
# file it must have written. statusline.py and the hook wiring hide a broken
# piece behind exit 0, so each one is looked at on its own.
SILENT = r"\A\Z"
SCRIPTS = {
    "statusline.py": ([], r"37%.*61%[\s\S]*--resume " + SESSION, None),
    "usage-statusline.py": ([], r"5h: 37%.* week: 61%", "scripts/usage-live.json"),
    "workload-gauge.py": (["--json"], r'"compute_pct": \d[\s\S]*"io_pct": \d', None),
    "usage-session-hook.py": ([], r"additionalContext.*37%.*61%", None),
    "model-switch-hook.py": ([], r"Model switch claude-a .*37%.*61%", None),
    "work-activity-hook.py": ([], SILENT, f"scripts/work-activity-{SESSION}.json"),
    "work-progress.py": (["set", "job", "--steps", "a,b", "--session", SESSION], r"job .*0/2.* a ",
                         f"scripts/work-progress-{SESSION}.json"),
    "usage-watch.py": ([], SILENT, "usage-history.jsonl"),
    "tokens-since.py": (["2026-01-01T00:00:00Z"], r"\A\{", None),
    "usage-calibrate-fable.py": (["--show-resets"], r"Free resets: none recorded", None),
    "usage-oauth-pull.py": ([], r"no usage data", None),  # turned off for this test
    "gauge-star.py": (["status"], r"asked +\w", None),
    "hands-off-flag.py": (["status"], r"the Mac is free", None),
    "ultracode-mark.py": (["status"], r'"active": false', None),
    "title-disambig-write.py": ([SESSION, "title", "summary"], SILENT, "scripts/title-disambig-cache.json"),
    "wire_settings.py": (["--dry-run"], r"every hook already present", None),
    "usage_common.py": ([], SILENT, None),
    "theme-watch-prompt-hook.py": ([], SILENT, None),
    "title-collision-prompt-hook.py": ([], SILENT, None),
    "fable-agent-posttooluse-hook.py": ([], SILENT, None),
    "fable-stale-prompt-hook.py": ([], SILENT, None),
    UPDATE_HOOK: ([], SILENT, None),  # checked in full by the updates below
}


def git(*args):
    return subprocess.run(["git", "-C", REPO, *args], check=True, capture_output=True).stdout


def vtuple(version):
    return tuple(int(p) for p in version.split("."))


def need(condition, what):
    if not condition:
        raise SystemExit(f"SMOKE TEST FAILED: {what}")


def read(path):
    with open(path, "rb") as f:
        return f.read()


def write(path, data):
    with open(path, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode())


class Mac:
    """A throwaway HOME plus the local folder that stands in for GitHub."""

    def __init__(self, work, name):
        self.work = os.path.join(work, name)
        self.home, self.github = os.path.join(self.work, "home"), os.path.join(self.work, "github")
        self.claude = os.path.join(self.home, ".claude")
        os.makedirs(self.home)
        os.makedirs(self.github)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "GITHUB_", "GH_"))}
        self.env.update(HOME=self.home, USERPROFILE=self.home, CLAUDE_USAGE_OAUTH_PULL="0",
                        PYTHONPATH=os.path.join(REPO, "tests", "fake_github"), FAKE_GITHUB=self.github)

    def shell(self, command, stdin="", timeout=60, cwd=None, **env):
        return subprocess.run(command, shell=True, input=stdin, capture_output=True, text=True,
                              timeout=timeout, cwd=cwd or self.home, env=dict(self.env, **env))

    def install(self, tree):
        r = self.shell("./install.sh", stdin="Y\nN\n", cwd=tree)
        need(r.returncode == 0, f"install.sh exited {r.returncode}: {r.stderr}")
        self.same_as(tree)

    def settings(self):
        return json.loads(read(os.path.join(self.claude, "settings.json")))

    def version(self):
        return read(os.path.join(self.claude, "claude-quota-gauge-version")).decode().strip()

    def render(self):
        r = self.shell(self.settings()["statusLine"]["command"], json.dumps(PAYLOAD))
        need(r.returncode == 0 and not r.stderr, f"the status line exited {r.returncode}: {r.stderr}")
        for part in ("5h", "37%", "week", "61%", "workload|compute", f"--resume {SESSION}"):
            need(re.search(part, r.stdout), f"the status line is missing {part!r}: {r.stdout!r}")
        need("couldn't draw" not in r.stdout, f"a row could not be drawn: {r.stdout!r}")
        return r.stdout

    def scripts(self, tree):
        """Every shipped script run directly, output and all."""
        shipped = {os.path.basename(p) for p in glob.glob(os.path.join(tree, "bin", "*.py"))}
        need(shipped == set(SCRIPTS), f"SCRIPTS in this file does not match bin/: {sorted(shipped ^ set(SCRIPTS))}")
        self.session()  # so the update hook has nothing due
        for name, (args, wants, leaves) in SCRIPTS.items():
            if leaves and os.path.exists(os.path.join(self.claude, leaves)):
                os.remove(os.path.join(self.claude, leaves))
            event = "PreModelSwitch" if name == "model-switch-hook.py" else "UserPromptSubmit"
            r = self.shell(shlex.join(["python3", os.path.join(self.claude, "scripts", name), *args]), json.dumps(
                dict(PAYLOAD, hook_event_name=event, prompt="hi", from_model="claude-a", to_model="claude-b")))
            need(r.returncode == 0 and "Traceback" not in r.stderr, f"{name} exited {r.returncode}: {r.stderr}")
            need(re.search(wants, r.stdout), f"{name} printed {r.stdout!r}, expected {wants!r}")
            need(not leaves or os.path.exists(os.path.join(self.claude, leaves)), f"{name} left no {leaves}")
        self.shell(f"python3 {self.claude}/scripts/work-progress.py clear --session {SESSION}")

    def hooks(self):
        """Every wired hook once, with the part that hides its errors taken off."""
        count = 0
        for event, groups in self.settings()["hooks"].items():
            for hook in (h for g in groups for h in g["hooks"] if UPDATE_HOOK not in h["command"]):
                command = hook["command"].replace(" 2>/dev/null || true", "")
                r = self.shell(command, json.dumps(dict(
                    PAYLOAD, hook_event_name=event, tool_name="Bash", tool_input={"command": "true"}, prompt="hi",
                    from_model="claude-a", to_model="claude-b")), timeout=hook["timeout"])
                need(r.returncode == 0 and "Traceback" not in r.stderr,
                     f"{event} hook {command} exited {r.returncode}: {r.stderr}")
                count += 1
        need(count > 5, f"only {count} hooks are wired")

    def session(self, due=False, **env):
        """What the update hook says at a session start, inside its own limit."""
        if due:
            for path in glob.glob(os.path.join(self.claude, "scripts", "claude-quota-gauge-update-check.json")):
                os.remove(path)
        hook = next(h for g in self.settings()["hooks"]["SessionStart"] for h in g["hooks"]
                    if UPDATE_HOOK in h["command"])
        r = self.shell(hook["command"], "{}", timeout=hook["timeout"], **env)
        need(r.returncode == 0 and not r.stderr, f"the update hook exited {r.returncode}: {r.stderr}")
        return r.stdout

    def update(self, expect):
        """Session starts until one of them is told `expect`."""
        said = self.session(due=True)
        deadline = time.time() + 90
        while expect not in said:
            need(time.time() < deadline, f"no session was told {expect!r}, only {said!r}")
            time.sleep(0.5)
            said += self.session()

    def snapshot(self):
        paths = glob.glob(os.path.join(self.claude, "scripts", "*.py")) + glob.glob(
            os.path.join(self.claude, "commands", "*.md"))
        return {os.path.relpath(p, self.claude): read(p) for p in paths}

    def same_as(self, tree, under="", except_for=()):
        for here, there in (("bin/*.py", "scripts"), ("commands/*.md", "commands")):
            for path in glob.glob(os.path.join(tree, here)):
                name = os.path.basename(path)
                installed = os.path.join(self.claude, under, there, name)
                need(name in except_for or os.path.exists(installed) and read(installed) == read(path),
                     f"{installed} is not the file from {os.path.basename(tree)}")

    def publish(self, tree, version, claims=None, broken=None, keep_bytes=None):
        """Makes `tree` the latest release and the head of main."""
        release = os.path.join(self.work, f"release-{version}")
        shutil.rmtree(release, ignore_errors=True)
        shutil.copytree(tree, release)
        write(os.path.join(release, "VERSION"), (claims or version) + "\n")
        if broken:
            path = os.path.join(release, "bin", broken[0])
            write(path, broken[1].encode() + read(path))
        packed = io.BytesIO()
        with tarfile.open(fileobj=packed, mode="w:gz") as tar:
            tar.add(release, arcname=f"claude-quota-gauge-{version}")
        write(os.path.join(self.github, f"v{version}.tar.gz"), packed.getvalue()[:keep_bytes])
        write(os.path.join(self.github, "latest"), version)
        self.push(release)
        return release

    def push(self, tree):
        main = os.path.join(self.github, "main")
        shutil.rmtree(main, ignore_errors=True)
        shutil.copytree(tree, main)


def checkout(ref, work):
    tree = os.path.join(work, ref)
    with tarfile.open(fileobj=io.BytesIO(git("archive", "--format=tar", ref))) as tar:
        tar.extractall(tree)
    return tree, read(os.path.join(tree, "VERSION")).decode().strip()


def bump(version, by=1):
    major, minor, patch = vtuple(version)
    return f"{major}.{minor}.{patch + by}"


def update_from(ref, head, head_version, work):
    old, old_version = checkout(ref, work)
    version = head_version if vtuple(head_version) > vtuple(old_version) else bump(old_version)
    mac = Mac(work, f"from-{ref}")
    mac.install(old)
    mac.render()
    release = mac.publish(head, version)
    mac.update(f"auto-updated {old_version} -> {version}")
    need(mac.version() == version, f"the version marker says {mac.version()}")
    mac.same_as(release)
    mac.render()
    mac.hooks()
    mac.scripts(release)
    print(f"ok  {old_version} ({ref[:7]}) updated itself to {version}")
    return mac, version


def stays_put(mac, version, before, what):
    need(mac.snapshot() == before, f"{what}: the installed files changed")
    need(mac.version() == version, f"{what}: the version marker moved to {mac.version()}")
    mac.render()
    print(f"ok  {what}")


def main():
    work = tempfile.mkdtemp()
    try:
        run(work)
    finally:
        shutil.rmtree(work, ignore_errors=True)  # a gauge sampler may still be writing there


def run(work):
    head, head_version = checkout("HEAD", work)

    fresh = Mac(work, "fresh")
    fresh.install(head)
    fresh.render()
    fresh.hooks()
    fresh.scripts(head)
    print(f"ok  a fresh install of {head_version}: status line, every hook, and all {len(SCRIPTS)} scripts directly")

    mac, version = update_from(LAST_FROM_MAIN, head, head_version, work)
    tags = [t for t in git("tag", "-l", "v*").decode().split() if re.fullmatch(r"v\d+\.\d+\.\d+", t)]
    latest = max(tags, key=lambda t: vtuple(t[1:]))
    if vtuple(latest[1:]) > (0, 33, 0):  # older tags have no updater, or the one above
        mac, version = update_from(latest, head, head_version, work)
    else:
        print(f"--  {latest} is the latest tag and has no updater to run")

    # From here on the updater being tested is HEAD's own.
    write(os.path.join(mac.claude, "scripts", "statusline_local.py"), "def rows(payload): return ['my own row']\n")
    mine = "my own command\n<!-- claude-quota-gauge: keep -->\n"
    write(os.path.join(mac.claude, "commands", "pending.md"), mine)
    replaced, before_update = version, mac.snapshot()
    version = bump(version)
    release = mac.publish(head, version, broken=("tokens-since.py", ""))
    write(os.path.join(mac.github, "requests.log"), "")
    mac.update(f"auto-updated {replaced} -> {version}")
    mac.same_as(release, except_for=("pending.md",))
    need("my own row" in mac.render().split("\n")[1], "the local row is not under the quota line")
    need(mac.snapshot()["commands/pending.md"] == mine.encode(), "a command marked keep was replaced")
    asked = read(os.path.join(mac.github, "requests.log")).decode().split()
    need(len(asked) == 2 and all(u.startswith("https://github.com/") for u in asked), f"it contacted {asked}")
    print("ok  local rows and a kept command survive an update; two requests, both to github.com")

    previous = {os.path.relpath(p, os.path.join(mac.claude, "claude-quota-gauge-previous")): read(p)
                for p in glob.glob(os.path.join(mac.claude, "claude-quota-gauge-previous", "*", "*"))}
    need(len(previous) > 20 and all(before_update[k] == v for k, v in previous.items()),
         "the previous files are not what was replaced")
    print("ok  the files it replaced are kept")

    before, bad = mac.snapshot(), bump(version)
    for what, says, how in (
        ("a status line that crashes", "previous version was put back", {"broken": ("statusline.py", "raise RuntimeError\n")}),
        ("a quota line that crashes", "previous version was put back", {"broken": ("usage-statusline.py", "raise RuntimeError\n")}),
        ("a workload gauge that crashes", "previous version was put back", {"broken": ("workload-gauge.py", "raise RuntimeError\n")}),
        ("a quota line that prints nothing and exits 0", "previous version was put back", {"broken": ("usage-statusline.py", "raise SystemExit(0)\n")}),
        ("a workload gauge that prints nothing and exits 0", "previous version was put back", {"broken": ("workload-gauge.py", "raise SystemExit(0)\n")}),
        ("a script that does not compile", "does not compile", {"broken": ("usage-session-hook.py", "def (\n")}),
        ("an archive of another version", "holds version 9.9.9", {"claims": "9.9.9"}),
        ("a cut-off download", "update failed", {"keep_bytes": 50_000}),
    ):
        mac.publish(head, bad, **how)
        mac.update(says)
        stays_put(mac, version, before, f"broken release, {what}: rolled back or refused")

    # Pushed to main but not released: neither tier may say or do anything.
    mac.push(mac.publish(head, "99.0.0"))
    write(os.path.join(mac.github, "latest"), version)
    for auto in ("1", "0"):
        said = mac.session(due=True, CLAUDE_QUOTA_GAUGE_AUTO_UPDATE=auto) + mac.session()
        need(said == "", f"it spoke about unreleased work: {said!r}")
    stays_put(mac, version, before, "pushed but not released: silent, nothing installed")
    print("SMOKE TEST PASSED")


if __name__ == "__main__":
    main()

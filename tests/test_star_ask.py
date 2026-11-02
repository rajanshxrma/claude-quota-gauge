"""Tests for 0.27.0's star ask (bin/gauge-star.py): it asks once per
machine, only in a terminal, only where a GitHub account already shows,
and never stars anything without a yes.

Run with:  python3 -m unittest discover -s tests -v

Nothing here reaches GitHub or the real keychain: `gh` and `security` are
stub scripts placed first on PATH that log every call, and HOME is a
throwaway folder. The interactive cases run the script on a real
pseudo-terminal, the way a person would meet the question.
"""
import json
import os
import select
import subprocess
import sys
import tempfile
import time
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(REPO_ROOT, "bin")
STAR = os.path.join(BIN, "gauge-star.py")

GH_STUB = """#!/bin/sh
echo "gh $*" >> "$STUB_LOG"
case "$1 $2" in
  "auth status") exit "${GH_AUTH_EXIT:-1}" ;;
esac
if [ "$1" = "api" ] && [ "$2" = "--method" ]; then exit 0; fi
if [ "$1" = "api" ]; then exit "${GH_STARRED_EXIT:-1}"; fi
exit 0
"""
SECURITY_STUB = """#!/bin/sh
echo "security $*" >> "$STUB_LOG"
exit "${KEYCHAIN_EXIT:-44}"
"""
OPEN_STUB = """#!/bin/sh
echo "open $*" >> "$STUB_LOG"
exit 0
"""


class StarHome(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = self._tmp.name
        self.stubs = os.path.join(self.home, "stubs")
        os.makedirs(self.stubs)
        os.makedirs(os.path.join(self.home, ".claude", "scripts"))
        for name, body in (("gh", GH_STUB), ("security", SECURITY_STUB),
                           ("open", OPEN_STUB), ("xdg-open", OPEN_STUB)):
            path = os.path.join(self.stubs, name)
            with open(path, "w") as f:
                f.write(body)
            os.chmod(path, 0o755)
        self.log = os.path.join(self.home, "calls.log")
        self.state = os.path.join(self.home, ".claude", "scripts", ".claude-quota-gauge-star-asked")

    def tearDown(self):
        self._tmp.cleanup()

    def env(self, **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GH_", "XDG_", "GIT_"))}
        env.update({"HOME": self.home, "PATH": self.stubs + ":/usr/bin:/bin",
                    "STUB_LOG": self.log, "PYTHONUTF8": "1"})
        env.update({k: str(v) for k, v in extra.items()})
        return env

    def calls(self):
        try:
            with open(self.log) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def gh_signed_in(self):
        os.makedirs(os.path.join(self.home, ".config", "gh"))
        with open(os.path.join(self.home, ".config", "gh", "hosts.yml"), "w") as f:
            f.write("github.com:\n    user: someone\n")

    def run_plain(self, *args, **env):
        return subprocess.run([sys.executable, STAR, *args], capture_output=True, text=True,
                              env=self.env(**env), stdin=subprocess.DEVNULL, timeout=30)

    def run_tty(self, answer, **env):
        """Runs `ask` on a pseudo-terminal, types `answer` once the question
        shows, and returns everything printed."""
        import pty
        master, slave = pty.openpty()
        proc = subprocess.Popen([sys.executable, STAR, "ask"], stdin=slave, stdout=slave,
                                stderr=slave, env=self.env(**env), close_fds=True)
        os.close(slave)
        out, typed, deadline = b"", False, time.time() + 20
        while time.time() < deadline:
            ready, _, _ = select.select([master], [], [], 0.2)
            if ready:
                try:
                    chunk = os.read(master, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                out += chunk
            if not typed and b"[y/N]" in out:
                os.write(master, answer.encode() + b"\r")
                typed = True
            if proc.poll() is not None and not ready:
                break
        proc.wait(timeout=10)
        os.close(master)
        return out.decode("utf-8", "replace")

    def answer(self):
        with open(self.state) as f:
            return json.load(f)["answer"]


class WhenNotToAsk(StarHome):
    def test_asked_without_any_github_account_and_a_yes_opens_the_page(self):
        out = self.run_tty("y")  # no gh hosts, no git credential, no keychain item
        self.assertIn("[y/N]", out)
        self.assertIn("press Star", out)
        self.assertTrue(any(c.startswith("open https://github.com/rajanshxrma/claude-quota-gauge")
                            for c in self.calls()))
        self.assertFalse(any("--method" in c for c in self.calls()))
        self.assertEqual(self.answer(), "yes-opened")

    def test_no_terminal_means_no_question_and_it_asks_another_time(self):
        self.gh_signed_in()
        r = self.run_plain("ask", GH_AUTH_EXIT=0)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertFalse(os.path.exists(self.state))

    def test_asked_once_is_asked_never_again(self):
        self.gh_signed_in()
        self.run_tty("n", GH_AUTH_EXIT=0)
        self.assertEqual(self.answer(), "no")
        out = self.run_tty("y", GH_AUTH_EXIT=0)
        self.assertNotIn("[y/N]", out)
        self.assertEqual(self.answer(), "no")

    def test_an_account_that_already_starred_it_is_never_asked(self):
        self.gh_signed_in()
        out = self.run_tty("y", GH_AUTH_EXIT=0, GH_STARRED_EXIT=0)
        self.assertNotIn("[y/N]", out)
        self.assertEqual(self.answer(), "already")
        self.assertFalse(any("--method" in c for c in self.calls()))

    def test_the_status_line_and_its_helpers_never_ask(self):
        for name in ("statusline.py", "usage-statusline.py", "usage_common.py",
                     "workload-gauge.py", "work-progress.py"):
            with open(os.path.join(BIN, name), encoding="utf-8") as f:
                self.assertNotIn("gauge-star", f.read(), name)


class TheQuestion(StarHome):
    def test_no_or_enter_stars_nothing(self):
        for reply in ("n", ""):
            if os.path.exists(self.state):
                os.remove(self.state)
            if not os.path.exists(os.path.join(self.home, ".config", "gh")):
                self.gh_signed_in()
            out = self.run_tty(reply, GH_AUTH_EXIT=0)
            self.assertIn("Star claude-quota-gauge on GitHub? One keypress, and it is how the "
                          "next person finds the gauge. [y/N]", out)
            self.assertIn("It won't ask again.", out)
            self.assertEqual(self.answer(), "no")
        self.assertFalse(any("--method" in c for c in self.calls()))

    def test_yes_stars_through_the_github_cli_exactly_once(self):
        self.gh_signed_in()
        out = self.run_tty("y", GH_AUTH_EXIT=0)
        self.assertIn("Thank you", out)
        puts = [c for c in self.calls() if "--method PUT" in c]
        self.assertEqual(puts, ["gh api --method PUT user/starred/rajanshxrma/claude-quota-gauge --silent"])
        self.assertEqual(self.answer(), "yes")

    def test_yes_without_the_cli_opens_the_page_instead(self):
        # a git credential for github.com is the only sign of an account
        with open(os.path.join(self.home, ".gitconfig"), "w") as f:
            f.write('[credential "https://github.com"]\n\thelper = osxkeychain\n')
        out = self.run_tty("y")  # gh auth status fails: not signed in
        self.assertIn("press Star", out)
        self.assertTrue(any(c.startswith("open https://github.com/rajanshxrma/claude-quota-gauge")
                            for c in self.calls()))
        self.assertFalse(any("--method" in c for c in self.calls()))

    def test_the_question_never_touches_the_keychain(self):
        out = self.run_tty("n", KEYCHAIN_EXIT=0)
        self.assertIn("[y/N]", out)
        self.assertFalse(any(c.startswith("security ") for c in self.calls()))


class TheUpdateFlowOffer(StarHome):
    def test_offered_once_with_local_signals_only(self):
        self.gh_signed_in()
        first = self.run_plain("offer", GH_AUTH_EXIT=0)
        self.assertIn("Star claude-quota-gauge on GitHub? One keypress", first.stdout)
        self.assertIn("never star without a yes", first.stdout)
        self.assertEqual(self.answer(), "offered")
        self.assertEqual(self.run_plain("offer", GH_AUTH_EXIT=0).stdout, "")
        # no network check and no keychain lookup where nobody is at the keyboard
        self.assertEqual(self.calls(), [])

    def test_the_update_hook_carries_the_offer_once(self):
        self.gh_signed_in()
        hook = os.path.join(BIN, "update-check-session-hook.py")
        code = ("import importlib.util, sys\n"
                f"spec = importlib.util.spec_from_file_location('hook', {hook!r})\n"
                "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
                f"m.SCRIPTS = {BIN!r}\n"
                "print(repr(m._star_offer())); print(repr(m._star_offer()))")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                           env=self.env(), timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        first, second = r.stdout.splitlines()
        self.assertIn("how the next person finds the gauge", first)
        self.assertEqual(second, "''")

    def test_offered_without_an_account_too_and_only_once(self):
        first = self.run_plain("offer", KEYCHAIN_EXIT=0)
        self.assertIn("y/n", first.stdout)
        self.assertEqual(self.answer(), "offered")
        self.assertEqual(self.run_plain("offer").stdout, "")
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)

""".github/release.sh: when it releases, when it refuses, when it takes back.

Runs in a throwaway clone with a stand-in for the gh command that writes down
what it was asked and "serves" the tag's archive to the updater.
"""
import os
import shutil
import subprocess
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GH = r"""#!/bin/bash
echo "$*" >> "$FAKE_GITHUB/gh.log"
case "$2" in
  view) echo "${UNPUBLISHED:-false}" ;;
  create)
    [[ -z "${TAMPER:-}" ]] || { echo "# changed" >> bin/statusline.py; git commit -qam tampered; }
    git archive --format=tar.gz --prefix="claude-quota-gauge/" -o "$FAKE_GITHUB/$3.tar.gz" HEAD
    [[ -z "${TAMPER:-}" ]] || git reset -q --hard HEAD~1 ;;
  edit) echo "${LATEST:-${3#v}}" > "$FAKE_GITHUB/latest" ;;
esac
"""


class ReleaseScriptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo = os.path.join(self.tmp, "repo")
        self.github = os.path.join(self.tmp, "github")
        os.makedirs(self.github)
        for part in ("bin", "commands", ".github"):
            shutil.copytree(os.path.join(REPO_ROOT, part), os.path.join(self.repo, part),
                            ignore=shutil.ignore_patterns("__pycache__"))
        self.put("repo/VERSION", "1.10.0\n")
        self.put("repo/CHANGELOG.md", "# Changelog\n\n## [1.10.0] - 2026-01-02\n\nnew things\n\n## [1.9.0] - 2026-01-01\n\nold things\n")
        self.put("gh", GH)
        os.chmod(os.path.join(self.tmp, "gh"), 0o755)
        self.env = dict(os.environ, PATH=self.tmp + os.pathsep + os.environ["PATH"], HOME=self.tmp,
                        FAKE_GITHUB=self.github, PYTHONPATH=os.path.join(REPO_ROOT, "tests", "fake_github"),
                        GIT_CONFIG_GLOBAL=os.devnull, PYTHONDONTWRITEBYTECODE="1",
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("commit", "-qm", "one")
        self.git("tag", "v1.9.0")

    def put(self, path, text):
        with open(os.path.join(self.tmp, path), "w") as f:
            f.write(text)

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True, capture_output=True)

    def release(self, **env):
        r = subprocess.run([".github/release.sh"], cwd=self.repo, env=dict(self.env, **env),
                           capture_output=True, text=True, timeout=60)
        log, calls = os.path.join(self.github, "gh.log"), []
        if os.path.exists(log):
            with open(log) as f:
                calls = [" ".join(line.split()[:3]) for line in f]
        return r.returncode, r.stdout + r.stderr, calls

    def test_a_higher_version_is_verified_then_made_the_latest(self):
        code, out, calls = self.release()
        self.assertEqual((code, calls), (0, ["release create v1.10.0", "release edit v1.10.0"]), out)
        self.assertIn("the served archive matches this commit", out)

    def test_an_archive_that_differs_is_taken_back(self):
        code, out, calls = self.release(TAMPER="1")
        self.assertEqual((code, calls), (1, ["release create v1.10.0", "release delete v1.10.0"]), out)
        self.assertIn("::error", out)

    def test_a_release_that_installs_cannot_see_fails(self):
        self.put("github/instant", "")
        code, out, calls = self.release(LATEST="1.9.0")
        self.assertEqual((code, calls), (1, ["release create v1.10.0", "release edit v1.10.0"]), out)
        self.assertIn("do not get v1.10.0", out)
        self.git("tag", "v1.10.0")
        os.remove(os.path.join(self.github, "latest"))
        self.assertEqual(self.release()[0], 1)

    def test_an_unchanged_version_releases_nothing(self):
        self.git("tag", "v1.10.0")
        self.put("github/latest", "1.10.0")
        self.assertEqual(self.release()[::2], (0, ["release view v1.10.0"]))
        self.put("repo/bin/new.py", "pass\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "two")
        self.assertIn("::warning", self.release()[1])
        self.assertEqual(self.release(UNPUBLISHED="true")[0], 1)

    def test_a_lower_version_or_a_missing_changelog_entry_fails(self):
        self.git("tag", "v1.11.0")
        self.assertIn("lower than the latest tag", self.release()[1])
        self.git("tag", "-d", "v1.11.0")
        self.put("repo/CHANGELOG.md", "# Changelog\n")
        code, out, calls = self.release()
        self.assertEqual((code, calls), (1, []))
        self.assertIn("no entry for 1.10.0", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)

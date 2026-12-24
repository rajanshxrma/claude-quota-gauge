#!/bin/bash
# The last step of the release workflow, run on main once the gate has passed:
# tags and releases HEAD when VERSION is higher than the latest tag.
set -euo pipefail

fail() { echo "::error title=Nothing was released::$1"; exit 1; }

# Installs learn of a release only from where releases/latest points. If that
# stops resolving, every install goes quiet for good and nobody is told.
check_latest() {
  python3 - "$version" <<'PY' || fail "installs asking for the latest release do not get $tag, so nobody is updated."
import importlib.util, sys, time
spec = importlib.util.spec_from_file_location("updater", "bin/update-check-session-hook.py")
updater = importlib.util.module_from_spec(spec)
spec.loader.exec_module(updater)
for wait in (2, 5, 10, 20, 0):  # a new release can take a moment to become the latest
    try:
        found = updater._latest_release()
    except OSError as e:
        found = e
    if found == sys.argv[1]:
        break
    print(f"the latest release reads as {found}")
    time.sleep(wait)
else:
    sys.exit(1)
PY
}

version="$(cat VERSION)"
tag="v$version"
latest="$(git tag -l 'v[0-9]*' --sort=-v:refname | sed -n 1p)"
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "VERSION is '$version', not a version number."

if [[ "$tag" == "$latest" ]]; then
  [[ "$(gh release view "$tag" --json isDraft,isPrerelease -q '.isDraft or .isPrerelease')" == false ]] ||
    fail "$tag is tagged but not published. Delete that tag and its release, then run this again."
  git diff --quiet "$tag" HEAD -- bin commands ||
    echo "::warning title=Not released::bin or commands changed since $tag but VERSION did not, so no install will get it."
  check_latest
  echo "$tag is already released, nothing to do."
  exit 0
fi
[[ "$(printf '%s\n%s\n' "$latest" "$tag" | sort -V | tail -1)" == "$tag" ]] || fail "VERSION $version is lower than the latest tag $latest."

notes="$(mktemp)"
awk -v head="## [$version]" 'index($0, "## [") == 1 { on = index($0, head) == 1; next } on' CHANGELOG.md > "$notes"
grep -q '[^[:space:]]' "$notes" || fail "CHANGELOG.md has no entry for $version."

# Published as a prerelease first: installs only ever look at the latest full
# release, so nobody can get this one until the archive GitHub really serves
# has been read by the updater and compared with this commit.
withdraw() {
  gh release delete "$tag" --cleanup-tag --yes || true
  fail "$tag could not be verified or published, so its release and tag were taken back."
}
trap withdraw ERR
gh release create "$tag" --target "$(git rev-parse HEAD)" --title "$tag" --notes-file "$notes" --prerelease
python3 - "$version" <<'PY'
import importlib.util, os, sys, time
spec = importlib.util.spec_from_file_location("updater", "bin/update-check-session-hook.py")
updater = importlib.util.module_from_spec(spec)
spec.loader.exec_module(updater)
for wait in (2, 5, 10, 20, 0):  # a new tag can take a moment to be served
    try:
        files = updater._read_release(updater._fetch_release(sys.argv[1]), sys.argv[1])
        break
    except OSError as e:
        print(e)
        if not wait:
            raise
        time.sleep(wait)
served = {("commands/" if p.endswith(".md") else "bin/") + os.path.basename(p): c for p, c in files.items()}
here = {f"{d}/{n}": open(f"{d}/{n}", "rb").read() for d, ext in (("bin", ".py"), ("commands", ".md"))
        for n in os.listdir(d) if n.endswith(ext)}
assert served == here, "the archive GitHub serves is not this commit"
print(f"the served archive matches this commit: {len(served)} files")
PY
gh release edit "$tag" --prerelease=false --latest
trap - ERR
check_latest
echo "released $tag"

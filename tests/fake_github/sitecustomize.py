"""Stands in for GitHub in any Python process that has this folder on PYTHONPATH.

The updater runs partly in a detached process, and the smoke test also runs
updaters from older versions, so the network is replaced underneath them here
rather than by patching functions inside one of them. FAKE_GITHUB names a
folder:

  latest          version of the published release (no file: nothing released)
  v1.2.3.tar.gz   the archive of that tag
  main/           the tree at the head of main, what 0.33.0 and older install from
  delay           seconds to wait before each answer
  instant         makes time.sleep return at once, for scripts that retry
  requests.log    written here: every URL asked for
"""
import io
import json
import os
import time
import urllib.error
import urllib.request

ROOT = os.environ.get("FAKE_GITHUB")
REPO = "rajanshxrma/claude-quota-gauge"


class Response(io.BytesIO):
    def __init__(self, url, data=b""):
        super().__init__(data)
        self._url = url

    def geturl(self):
        return self._url


def _read(*parts):
    with open(os.path.join(ROOT, *parts), "rb") as f:
        return f.read()


def _answer(url):
    if url == f"https://github.com/{REPO}/releases/latest":
        if not os.path.exists(os.path.join(ROOT, "latest")):
            return Response(f"https://github.com/{REPO}/releases")
        return Response(f"https://github.com/{REPO}/releases/tag/v" + _read("latest").decode().strip())
    archive = f"https://github.com/{REPO}/archive/refs/tags/"
    if url.startswith(archive):
        return Response(url, _read(url[len(archive):]))
    raw = f"https://raw.githubusercontent.com/{REPO}/main/"
    if url.startswith(raw):
        return Response(url, _read("main", *url[len(raw):].split("/")))
    listing = f"https://api.github.com/repos/{REPO}/contents/"
    if url.startswith(listing):
        names = sorted(os.listdir(os.path.join(ROOT, "main", url[len(listing):].split("?")[0])))
        return Response(url, json.dumps([{"name": n} for n in names]).encode())
    raise FileNotFoundError(url)


def urlopen(request, *args, **kwargs):
    url = getattr(request, "full_url", request)
    with open(os.path.join(ROOT, "requests.log"), "a") as f:
        f.write(url + "\n")
    if os.path.exists(os.path.join(ROOT, "delay")):
        time.sleep(float(_read("delay")))
    try:
        return _answer(url)
    except OSError:
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)


if ROOT:
    urllib.request.urlopen = urlopen
    if os.path.exists(os.path.join(ROOT, "instant")):
        time.sleep = lambda seconds: None

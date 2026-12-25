"""Finds newer Legate releases on GitHub and downloads them for Decky to install."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import ssl
import tempfile
import urllib.request

try:
    # Decky's bundled Python may not find the system's certificates, so use the ones Decky itself uses.
    import certifi
    CA_FILE = certifi.where()
except ImportError:
    CA_FILE = None

REPO = "Maikuh/legate"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
TIMEOUT = 10
MAX_BYTES = 20_000_000


def number(version):
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version)
    if not match:
        raise ValueError(f"Unexpected version {version!r}")
    return tuple(map(int, match.groups()))


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Legate"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT, context=ssl.create_default_context(cafile=CA_FILE)) as reply:
            data = reply.read(MAX_BYTES + 1)
    except OSError as exc:
        raise OSError(f"Couldn't reach GitHub: {getattr(exc, 'reason', exc)}") from exc
    if len(data) > MAX_BYTES:
        raise ValueError("GitHub sent more data than a Legate release has")
    return data


def newer(installed):
    """The latest release if it is newer than the installed version, otherwise None."""
    release = json.loads(fetch(LATEST))
    latest = number(release["tag_name"])
    if latest <= number(installed):
        return None
    version = ".".join(map(str, latest))
    name = f"Legate-{version}.zip"
    digest = next((a.get("digest") for a in release["assets"] if a["name"] == name), None) or ""
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError(f"Legate {version} has no download with a checksum")
    return dict(version=version, sha256=digest.removeprefix("sha256:"),
                url=f"https://github.com/{REPO}/releases/download/v{version}/{name}")


def download(release):
    """Decky removes the installed plugin before it checks a hash, so only a verified file may reach it."""
    data = fetch(release["url"])
    if hashlib.sha256(data).hexdigest() != release["sha256"]:
        raise ValueError("The download does not match the release's checksum. Nothing was installed.")
    # mkdtemp's folder is private to root, so nothing can swap the file before Decky reads it.
    file = Path(tempfile.mkdtemp(prefix="legate-update-")) / "Legate.zip"
    file.write_bytes(data)
    return file


def discard(file):
    shutil.rmtree(file.parent, ignore_errors=True)

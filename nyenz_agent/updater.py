"""Updates from the app's own GitHub releases.

An update can't break the app: the download is checked, it only runs when no task is open, the installer keeps a copy of
the version you have, tests the new one, and puts the old one back by itself if the test fails. Your data is in another folder.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import __version__

log = logging.getLogger(__name__)
API = "https://api.github.com/repos/nyenz/agent/releases/latest"
SETUP = re.compile(r"^FanOut-Setup-(\d+\.\d+\.\d+)\.exe$")  # the file name older versions look for, so they can find this one
LIMIT = 600 * 1024 * 1024


class UpdateError(Exception):
    """Plain words. Nothing was changed."""


@dataclass
class Release:
    version: str
    notes: str
    url: str
    sha_url: str


def parse(text: str) -> tuple[int, ...] | None:
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", (text or "").strip())
    return tuple(int(n) for n in match.groups()) if match else None


def _open(url: str, timeout: float):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" and parts.hostname not in ("127.0.0.1", "localhost"):
        raise UpdateError("The update address didn't look safe. Nothing was changed.")
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": f"NyenzAgent/{__version__}"}), timeout=timeout)


def newest(api: str = API) -> Release | None:
    """The newest release with a Windows installer and its checksum. None when offline or there is none."""
    try:
        with _open(api, 10) as response:
            data = json.loads(response.read(2_000_000))
        assets = {a["name"]: a["browser_download_url"] for a in data.get("assets", [])}
        for name, url in assets.items():
            match = SETUP.match(name)
            if match and f"{name}.sha256" in assets and parse(data.get("tag_name", "")) == parse(match[1]):
                return Release(match[1], str(data.get("body") or ""), url, assets[f"{name}.sha256"])
    except (OSError, ValueError, KeyError, TypeError, UpdateError):
        log.info("Update check skipped (offline, or no release to use)")
    return None


def check(current: str = __version__, api: str = API) -> Release | None:
    release = newest(api)
    return release if release and parse(release.version) > parse(current) else None


def download(release: Release, progress=lambda _done, _total: None) -> Path:
    folder = Path(tempfile.mkdtemp(prefix="nyenz-agent-update-"))
    target = folder / f"FanOut-Setup-{release.version}.exe"
    digest, done = hashlib.sha256(), 0
    try:
        with _open(release.sha_url, 30) as response:
            wanted = re.search(r"\b[0-9a-fA-F]{64}\b", response.read(4000).decode("ascii", "replace"))
        if not wanted:
            raise UpdateError("The update's fingerprint was missing. Nothing was changed.")
        with _open(release.url, 60) as response, target.open("wb") as out:
            total = int(response.headers.get("Content-Length") or 0)
            while block := response.read(1 << 18):
                done += len(block)
                if done > LIMIT:
                    raise UpdateError("The update was bigger than expected. Nothing was changed.")
                out.write(block)
                digest.update(block)
                progress(done, total)
        if digest.hexdigest() != wanted[0].lower():
            raise UpdateError("The download was damaged. Nothing was changed. Try again later.")
        return target
    except OSError as exc:
        shutil.rmtree(folder, ignore_errors=True)
        raise UpdateError("The update couldn't be downloaded. Check the internet and try again. Nothing was changed.") from exc
    except UpdateError:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def can_install() -> bool:
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def install(setup: Path, background: bool) -> None:
    """Start the installer on its own; it closes this app, updates, tests, and opens the app again."""
    flags = 0x00000008 | 0x00000200 if sys.platform == "win32" else 0
    subprocess.Popen([str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS", f"/relaunch={2 if background else 1}"],
                     creationflags=flags, close_fds=True)

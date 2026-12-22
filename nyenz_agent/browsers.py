"""The browsers already on this computer, and the profiles (accounts) inside them. Read only."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

KNOWN = {
    "brave": ("Brave", "brave.exe", "BraveSoftware/Brave-Browser"),
    "chrome": ("Google Chrome", "chrome.exe", "Google/Chrome"),
    "edge": ("Microsoft Edge", "msedge.exe", "Microsoft/Edge"),
    "firefox": ("Firefox", "firefox.exe", ""),
}


def _app_path(exe: str) -> Path | None:
    if sys.platform != "win32":
        return None
    import winreg

    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as key:
                path = Path(str(winreg.QueryValue(key, None)).strip('"'))
                if path.is_file():
                    return path
        except OSError:
            continue
    return None


def profiles_in(user_data: Path) -> list[dict]:
    """[{'folder': 'Profile 1', 'name': 'Work'}] from the browser's own 'Local State' file."""
    try:
        cache = json.loads((user_data / "Local State").read_text(encoding="utf-8"))["profile"]["info_cache"]
        found = [{"folder": folder, "name": str(info.get("name") or folder)} for folder, info in cache.items()
                 if (user_data / folder).is_dir()]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []

    def order(p: dict) -> tuple[int, str]:
        tail = p["folder"].rsplit(" ", 1)[-1]
        return (int(tail) if tail.isdigit() else 0, p["folder"])

    return sorted(found, key=order)


def scan() -> list[dict]:
    out = []
    local = Path(os.environ.get("LOCALAPPDATA") or "")
    for key, (name, exe, folder) in KNOWN.items():
        path = _app_path(exe)
        if path is None:
            continue
        out.append({"id": key, "name": name, "exe": str(path),
                    "profiles": profiles_in(local / folder / "User Data") if folder else []})
    return out


def command(browser: dict, url: str, profile: str = "") -> list[str]:
    """Open one new ordinary window. No special switches: it is the person's own browser, as they use it."""
    if browser["id"] == "firefox":
        return [browser["exe"], "-new-window", url]
    known = {p["folder"] for p in browser["profiles"]}
    chosen = [f"--profile-directory={profile}"] if profile in known else []
    return [browser["exe"], *chosen, "--new-window", url]

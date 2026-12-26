"""The browsers already on this computer, and the profiles (accounts) inside them. Read only."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

KNOWN = {
    "brave": ("Brave", "brave.exe", "BraveSoftware/Brave-Browser"),
    "chrome": ("Google Chrome", "chrome.exe", "Google/Chrome"),
    "edge": ("Microsoft Edge", "msedge.exe", "Microsoft/Edge"),
    "firefox": ("Firefox", "firefox.exe", ""),
}

EXES = {"brave.exe", "chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "vivaldi.exe"}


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
        return [browser["exe"], "-new-window", *([url] if url else [])]
    known = {p["folder"] for p in browser["profiles"]}
    chosen = [f"--profile-directory={profile}"] if profile in known else []
    return [browser["exe"], *chosen, "--new-window", *([url] if url else [])]



def last_profile(browser: dict) -> str:
    """The folder of the profile that was used last."""
    try:
        state = json.loads((Path(os.environ.get("LOCALAPPDATA") or "") / KNOWN[browser["id"]][2] / "User Data" / "Local State").read_text(encoding="utf-8"))
        last = str(state["profile"].get("last_used") or "")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        last = ""
    folders = [p["folder"] for p in browser["profiles"]]
    return last if last in folders else folders[0] if folders else ""


_FILES = {".exe", ".bat", ".cmd", ".ps1", ".vbs", ".msi", ".js", ".lnk", ".txt", ".pdf", ".docx", ".xlsx"}


def is_web(target: str) -> bool:
    """A web address, with or without https in front."""
    return bool(re.match(r"^https?://", target, re.I) or (re.fullmatch(r"[\w-]+(\.[\w-]+)+(:\d+)?(/\S*)?", target) and Path(target).suffix.lower() not in _FILES))


SITES = {"chatgpt": "chatgpt.com", "gpt": "chatgpt.com", "claude": "claude.ai/new", "gemini": "gemini.google.com/app", "google": "google.com", "youtube": "youtube.com",
         "deepseek": "chat.deepseek.com", "qwen": "chat.qwen.ai", "grok": "grok.com", "gmail": "mail.google.com"}
_WORDS = r"\b(open|start|launch|please|my|the|browsers?|windows?|profiles?|accounts?|called|named|of|with|in|new)\b"


def understand(text: str, installed: list[dict], usual: str = "") -> dict | None:
    """Commands about browser profiles: 'open all my Brave profiles', 'open Brave profile Claude at gemini', 'how many profiles do I have'.

    None: the text is about something else. {'do': 'list'|'open', 'browser': ..., 'profiles': [...], 'url': ...} otherwise; 'unknown' names a profile that isn't there.
    """
    t = re.sub(r"\s+", " ", text.strip().rstrip(".!?")).lower()
    named = next((b for b in installed if re.search(rf"\b{b['id']}\b", t)), None)
    says_profile = bool(re.search(r"\bprofiles?\b", t))
    if not installed or not (says_profile or named):
        return None
    b = named or next((b for b in installed if b["id"] == usual), None) or max(installed, key=lambda x: len(x["profiles"]))
    out = {"do": "open", "browser": b, "profiles": [], "url": ""}
    if says_profile and re.match(r"(how many|list|show|name|what|which|count)\b", t):
        return out | {"do": "list"}
    if not re.match(r"(please )?(open|start|launch)\b", t):
        return None
    site = re.search(r",? (?:at|on|to|and open|and go to|and visit) (\S+)$", t)
    if site and (site[1] in SITES or re.fullmatch(r"(https?://)?[\w-]+(\.[\w-]+)+\S*", site[1])):
        t, url = t[: site.start()], SITES.get(site[1], site[1])
        out["url"] = url if "://" in url else "https://" + url
    many = re.match(r"(?:please )?(?:open|start|launch) (all|every|each|both|\d+|two|three|four|five|six)\b", t)
    if many and says_profile:
        n = {"two": 2, "both": 2, "three": 3, "four": 4, "five": 5, "six": 6}.get(many[1]) or (int(many[1]) if many[1].isdigit() else len(b["profiles"]))
        return out | {"profiles": b["profiles"][: max(1, n)]}
    wanted = re.sub(r"\s+", " ", re.sub(_WORDS, " ", re.sub(rf"\b{b['id']}\b", " ", t))).strip()
    if not wanted:
        return None
    names = [(p["name"].lower(), p) for p in b["profiles"]]
    hits = [p for n, p in names if n == wanted] or [p for n, p in names if n.startswith(wanted)] or [p for n, p in names if wanted in n]
    if len(hits) == 1 or (hits and hits[0]["name"].lower() == wanted):
        return out | {"profiles": hits[:1]}
    return out | {"unknown": wanted} if says_profile else None

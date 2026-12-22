"""The online AI keys, locked with this Windows account (DPAPI). They never reach the logs or the screen again."""

from __future__ import annotations

import base64
import ctypes
import sys

from .paths import data_dir
from .store import read_json, write_json

NAMES = ("gemini", "openrouter")


def _dpapi(data: bytes, lock: bool) -> bytes:
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    buffer = ctypes.create_string_buffer(data, len(data))
    source, out = Blob(len(data), buffer), Blob()
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    call = crypt32.CryptProtectData if lock else crypt32.CryptUnprotectData
    if not call(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(out)):
        raise OSError(ctypes.get_last_error(), "Windows could not lock or unlock the key")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        ctypes.WinDLL("kernel32").LocalFree(ctypes.cast(out.data, ctypes.c_void_p))


def _path():
    return data_dir() / "keys.json"


def save(name: str, value: str) -> None:
    if name not in NAMES:
        raise ValueError("Unknown key.")
    value = value.strip()
    if value and (len(value) < 10 or len(value) > 400 or any(c.isspace() for c in value)):
        raise ValueError("That doesn't look like a key. Copy the whole key and paste it again.")
    stored = read_json(_path(), {})
    if not value:
        stored.pop(name, None)
    elif sys.platform == "win32":
        stored[name] = "dpapi:" + base64.b64encode(_dpapi(value.encode(), True)).decode()
    else:
        stored[name] = "plain:" + value  # only when developing on another system
    write_json(_path(), stored)


_seen: tuple = ()  # (the key file's mark, what it held): unlocked again only when the file changed


def load(name: str) -> str:
    global _seen
    try:
        at = _path().stat()
        mark = (str(_path()), at.st_mtime_ns, at.st_size)
    except OSError:
        return ""
    if not _seen or _seen[0] != mark:
        _seen = (mark, {n: _load(n) for n in NAMES})
    return _seen[1].get(name, "")


def _load(name: str) -> str:
    raw = read_json(_path(), {}).get(name, "")
    try:
        if raw.startswith("dpapi:") and sys.platform == "win32":
            return _dpapi(base64.b64decode(raw[6:]), False).decode()
        return raw[6:] if raw.startswith("plain:") else ""
    except (OSError, ValueError):
        return ""  # copied from another computer or account: the person pastes it again

"""Start with Windows, quietly beside the clock. One entry for this Windows user only."""

from __future__ import annotations

import sys

KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "NyenzAgent"


def set_enabled(on: bool) -> None:
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as key:
        if on:
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, f'"{sys.executable}" --background')
        else:
            try:
                winreg.DeleteValue(key, NAME)
            except FileNotFoundError:
                pass

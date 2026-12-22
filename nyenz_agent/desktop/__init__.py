"""The computer as the agent sees it: windows, controls, pictures, mouse, keyboard, clipboard."""

from __future__ import annotations

import sys


def real_desktop():
    if sys.platform != "win32":
        raise RuntimeError("Nyenz Automation Agent controls Windows only.")
    from .win import WindowsDesktop

    return WindowsDesktop()

"""Where Nyenz Automation Agent keeps things. Program files and personal data never share a folder."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def data_dir() -> Path:
    """Tasks, history, settings. NYENZ_AGENT_HOME moves it (used by the tests)."""
    override = os.environ.get("NYENZ_AGENT_HOME")
    if override:
        base = Path(override)
    elif sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "NyenzAgent"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "NyenzAgent"
    base.mkdir(parents=True, exist_ok=True)
    return base


def models_dir() -> Path:
    """The AI models are big, so they stay on this computer only (Local, not Roaming)."""
    if os.environ.get("NYENZ_AGENT_MODELS"):
        base = Path(os.environ["NYENZ_AGENT_MODELS"])
    elif sys.platform == "win32" and not os.environ.get("NYENZ_AGENT_HOME"):
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "NyenzAgent" / "models"
    else:
        base = data_dir() / "models"
    base.mkdir(parents=True, exist_ok=True)
    return base


def old_results_dir() -> Path | None:
    """Answers saved by the old version (called FanOut inside). Never touched, only opened."""
    base = Path(os.environ.get("APPDATA") or "") / "FanOut" / "results"
    return base if os.environ.get("APPDATA") and base.is_dir() else None


def program_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def ui_dir() -> Path:
    return program_dir() / "nyenz_agent" / "ui"


def engine_exe() -> Path:
    """The local AI engine (llama.cpp) that ships inside the app."""
    override = os.environ.get("NYENZ_AGENT_ENGINE")
    if override:
        return Path(override)
    return program_dir() / "engine" / ("llama-server.exe" if sys.platform == "win32" else "llama-server")


def user_folder(name: str) -> Path:
    """The person's own Documents or Downloads, also when Windows keeps it in OneDrive or on another disk."""
    override = os.environ.get("NYENZ_AGENT_HOME")
    if override:
        base = Path(override) / name
        base.mkdir(parents=True, exist_ok=True)
        return base
    if sys.platform == "win32":
        import winreg

        value = {"Documents": "Personal", "Downloads": "{374DE290-123F-4565-9164-39C4925E467B}"}[name]
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
                found = Path(os.path.expandvars(winreg.QueryValueEx(key, value)[0]))
            if found.is_dir():
                return found
        except OSError:
            pass
    return Path.home() / name

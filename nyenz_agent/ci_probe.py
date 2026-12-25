"""Used only by the automatic checks: walks through the installed app's own window and writes what it saw."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path


def probe(window, quit_all) -> None:
    seen: dict = {"pages": []}
    try:
        end = time.monotonic() + 60
        while time.monotonic() < end and not window.evaluate_js("!!window.nyenzReady"):
            time.sleep(0.5)
        for name in ("desk", "chats", "tasks", "answers", "accounts", "brain", "laptop", "settings"):
            window.evaluate_js(f"go('{name}')")
            time.sleep(1.2)
            seen["pages"].append(window.evaluate_js(
                "document.querySelector('#main h1, #main h2')?.textContent + ' | ' + document.querySelectorAll('#main button').length"))
            _picture(name)
        seen["font"] = window.evaluate_js("document.fonts.check('600 18px \"Agent Slab\"')")
        from .desktop.win import is_inside

        seen["inside"] = is_inside(int(window.native.Handle.ToInt64()))
        asleep = "document.documentElement.classList.contains('asleep')"
        window.minimize()
        time.sleep(3)
        seen["sleeps"] = window.evaluate_js(asleep)
        window.restore()
        time.sleep(1.5)
        seen["wakes"] = not window.evaluate_js(asleep)
        seen["ready"] = window.evaluate_js("!!window.nyenzReady")
    except Exception as exc:
        seen["error"] = repr(exc)
    Path(os.environ["NYENZ_AGENT_CI"]).write_text(json.dumps(seen), encoding="utf-8")
    quit_all()


def _picture(name: str) -> None:
    folder = os.environ.get("NYENZ_AGENT_CI_SHOTS")
    if folder:
        import mss
        import mss.tools

        Path(folder).mkdir(parents=True, exist_ok=True)
        with mss.mss() as grabber:
            shot = grabber.grab(grabber.monitors[1])
            mss.tools.to_png(shot.rgb, shot.size, output=str(Path(folder) / f"app-{name}.png"))

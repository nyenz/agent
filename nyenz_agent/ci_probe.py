"""Used only by the automatic checks: walks through the installed app's own window and writes what it saw."""

from __future__ import annotations

import json
import os
import subprocess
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
        seen["bar"] = _bar(window)
        seen["ready"] = window.evaluate_js("!!window.nyenzReady")
    except Exception as exc:
        seen["error"] = repr(exc)
    Path(os.environ["NYENZ_AGENT_CI"]).write_text(json.dumps(seen), encoding="utf-8")
    quit_all()


def _bar(window) -> dict:
    """The small bar: over everything, without taking the keyboard, and its buttons and dragging work with a real mouse."""
    import ctypes
    from ctypes import wintypes

    from .desktop.win import EnumProc, user32

    subprocess.Popen(["notepad.exe"])
    time.sleep(3)
    window.evaluate_js("pywebview.api.record()")

    def find() -> tuple | None:
        found = []

        def each(hwnd, _):
            title = ctypes.create_unicode_buffer(80)
            user32.GetWindowTextW(hwnd, title, 80)
            box = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(box))
            if title.value.endswith("Agent bar") and box.left > -5000:
                found.append((box.left, box.top, box.right, box.bottom))
            return True

        user32.EnumWindows(EnumProc(each), 0)
        return found[0] if found else None

    def press(x: int, y: int, to: tuple | None = None) -> None:
        user32.SetCursorPos(x, y)
        time.sleep(0.3)
        user32.mouse_event(2, 0, 0, 0, 0)
        for n in range(1, 11 if to else 0):
            time.sleep(0.06)
            user32.SetCursorPos(x + (to[0] - x) * n // 10, y + (to[1] - y) * n // 10)
        time.sleep(0.15)
        user32.mouse_event(4, 0, 0, 0, 0)
        time.sleep(1.2)

    state = lambda: window.evaluate_js("S.recording && S.recording.state")  # noqa: E731
    end = time.monotonic() + 30
    while time.monotonic() < end and not find():
        time.sleep(0.3)
    time.sleep(1.5)
    _picture("bar")
    box, front = find(), user32.GetForegroundWindow()
    out = {"box": box, "minimised": bool(user32.IsIconic(int(window.native.Handle.ToInt64()))), "state": state()}
    if not box:
        return out
    height = box[3] - box[1]
    press(box[2] - 95 * height // 58, (box[1] + box[3]) // 2)  # Start
    window.evaluate_js("refresh()")
    time.sleep(1)
    out |= {"started": state(), "kept_front": user32.GetForegroundWindow() == front}
    press(box[0] + 60, box[1] + 14, (box[0] - 240, box[1] - 186))
    moved = find()
    out["dragged"] = [moved[0] - box[0], moved[1] - box[1]] if moved else None
    _picture("bar-dragged")
    window.evaluate_js("pywebview.api.stop_record()")
    time.sleep(2.5)
    out["gone"] = find() is None
    out["back"] = not user32.IsIconic(int(window.native.Handle.ToInt64()))
    return out


def _picture(name: str) -> None:
    folder = os.environ.get("NYENZ_AGENT_CI_SHOTS")
    if folder:
        import mss
        import mss.tools

        Path(folder).mkdir(parents=True, exist_ok=True)
        with mss.mss() as grabber:
            shot = grabber.grab(grabber.monitors[1])
            mss.tools.to_png(shot.rgb, shot.size, output=str(Path(folder) / f"app-{name}.png"))

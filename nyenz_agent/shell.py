"""The window and the small icon beside the clock. Closing the window leaves the agent working."""

from __future__ import annotations

import logging
import os
import sys
import threading

from . import APP_NAME, paths
from .api import Api
from .desktop import autostart, real_desktop
from .floating import FloatingBar
from .store import Settings

log = logging.getLogger(__name__)
BACK = {"dispatch": "#EBEFED", "night": "#111716", "plum": "#F0ECF0"}


def _dark_title(window, theme: str) -> None:
    """The bar with the close button takes the app's own colour (Windows 11)."""
    if sys.platform != "win32":
        return
    import ctypes

    colour = {"dispatch": 0x0030320C, "night": 0x00171F1E, "plum": 0x003A1D34}.get(theme, 0)
    try:
        hwnd = window.native.Handle.ToInt64()
        for attribute, value in ((20, 1), (35, colour), (36, 0x00F4F7F8)):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), attribute, ctypes.byref(ctypes.c_int(value)), 4)
    except Exception:
        log.info("The title bar keeps its normal colour")


def run(background: bool, listen) -> int:
    import pystray
    import webview
    from PIL import Image

    settings = Settings()
    icon_image = Image.open(paths.ui_dir() / "icon.png")
    state = {"quitting": False, "hidden": background, "told": False, "placed": False, "hwnd": 0}
    tray: pystray.Icon | None = None

    def notify(title: str, text: str) -> None:
        if tray is not None:
            try:
                tray.notify(text[:240], title[:60])
            except Exception:
                log.exception("A pop-up message could not be shown")

    screen = webview.screens[0] if webview.screens else None
    width = min(1180, screen.width - 60) if screen else 1180
    height = min(760, screen.height - 90) if screen else 760
    api = Api(real_desktop(), settings, notify)
    window = webview.create_window(APP_NAME, str(paths.ui_dir() / "index.html"), js_api=api, width=width, height=height, min_size=(420, 560), hidden=background,
                                   background_color=BACK[settings["theme"]], text_select=True)
    api._window = window
    bar = FloatingBar(api, settings)

    def fit() -> None:
        if sys.platform != "win32":
            return
        try:
            from .desktop.win import fit_on_screen

            fit_on_screen(int(window.native.Handle.ToInt64()), centre=not state["placed"])
            state["placed"] = True
        except Exception:
            log.exception("The window could not be moved into view")

    def wake() -> None:
        """The screens stop asking for news while nobody can see them. Now somebody can."""
        try:
            window.evaluate_js("window.nyenzWake && nyenzWake()")
        except Exception:
            log.exception("The window could not be woken")

    def out_of_sight() -> bool:
        if state["hidden"] or sys.platform != "win32":
            return state["hidden"]
        try:
            from .desktop.win import user32

            return bool(user32.IsIconic(state["hwnd"] or 0))
        except Exception:
            return False

    def shown() -> None:
        _dark_title(window, settings["theme"])
        if sys.platform == "win32":
            state["hwnd"] = int(window.native.Handle.ToInt64())
        if not background:
            fit()

    def show(*_args) -> None:
        state["hidden"] = False
        window.show()
        window.restore()
        fit()
        threading.Thread(target=wake, daemon=True).start()

    def quit_all(*_args) -> None:
        state["quitting"] = True
        bar.closing = True
        api._close()
        if tray is not None:
            tray.stop()
        bar.close()
        window.destroy()

    def closing() -> bool:
        if state["quitting"]:
            return True
        state["hidden"] = True
        threading.Thread(target=window.hide, daemon=True).start()
        if not state["told"]:
            state["told"] = True
            notify("Still here", "Nyenz Automation Agent keeps working beside the clock. Right-click its icon to close it fully.")
        return False

    def in_front() -> bool:
        if sys.platform != "win32":
            return True
        from .desktop.win import user32

        return not out_of_sight() and int(user32.GetForegroundWindow() or 0) == state["hwnd"]

    def step_aside() -> None:
        if not state["hidden"]:
            window.minimize()

    window.events.closing += closing
    api._in_front, api._step_aside, api._come_back, api._drag_bar, api._size_bar = in_front, step_aside, show, bar.drag, bar.resize
    window.events.shown += shown
    window.events.restored += lambda: threading.Thread(target=wake, daemon=True).start()
    api._quit, api._hidden, api._unseen = quit_all, lambda: state["hidden"], out_of_sight
    tray = pystray.Icon("nyenz-agent", icon_image, APP_NAME, pystray.Menu(
        pystray.MenuItem("Open", show, default=True),
        pystray.MenuItem("Pause", lambda: api._runner.set_paused(not api._runner.paused), checked=lambda _i: api._runner.paused),
        pystray.MenuItem("Close fully", quit_all)))
    tray.run_detached()
    listen(show)
    autostart.set_enabled(settings["start_with_windows"])

    def after_start() -> None:
        threading.Thread(target=api._update_loop, name="updates", daemon=True).start()
        threading.Thread(target=api._engine.graphics, name="graphics", daemon=True).start()
        if sys.platform == "win32":
            threading.Thread(target=bar.run, name="small-bar", daemon=True).start()
        if os.environ.get("NYENZ_AGENT_CI"):
            from .ci_probe import probe

            probe(window, quit_all, api)

    webview.start(after_start, gui="edgechromium" if sys.platform == "win32" else None, private_mode=True, debug=False)
    return 0

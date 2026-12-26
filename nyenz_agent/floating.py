"""The small bar that stays over every other window. It never takes the keyboard away from what the person is doing."""

from __future__ import annotations

import logging
import sys
import threading
import time

from . import paths

log = logging.getLogger(__name__)
AWAY = -20_000  # while it isn't needed it waits outside the screen: hiding it for real would make Windows bring it back with the keyboard
SIZE = (420, 58)
MARGIN = 18


class FloatingBar:
    def __init__(self, api, settings) -> None:
        self.api, self.settings = api, settings
        self.window = None
        self.hwnd = 0
        self.shown = False
        self.size = SIZE
        self.closing = False
        self._lock = threading.RLock()

    def run(self) -> None:
        """Shows and hides the bar as it is needed. The window itself is made only when it is needed for the first time."""
        while not self.closing:
            try:
                wanted = self.api._bar() is not None
                if wanted and self.window is None:
                    self._make()
                if self.window is not None and wanted != self.shown:
                    self._show(wanted)
            except Exception:
                log.exception("The small bar could not be shown")
                time.sleep(3)
            time.sleep(0.25)

    def _make(self) -> None:
        import webview

        from .desktop.win import user32

        front = user32.GetForegroundWindow()
        self.window = webview.create_window("Nyenz Automation Agent bar", str(paths.ui_dir() / "bar.html"), js_api=self.api,
                                            width=SIZE[0], height=SIZE[1], x=AWAY, y=AWAY,
                                            min_size=(200, 40), resizable=False, frameless=True, easy_drag=False, focus=False, on_top=True, shadow=True,
                                            background_color="#0B302E")
        self.window.events.closing += lambda: self.closing
        self.window.events.shown.wait(20)
        self.hwnd = int(self.window.native.Handle.ToInt64())
        style = user32.GetWindowLongW(self.hwnd, -20)
        user32.SetWindowLongW(self.hwnd, -20, style | 0x08000000 | 0x80)  # takes no keyboard, and is not in the taskbar or Alt+Tab
        if front and user32.GetForegroundWindow() == self.hwnd:
            user32.SetForegroundWindow(front)
        end = time.monotonic() + 20
        while time.monotonic() < end and not self.window.evaluate_js("!!window.nyenzReady"):
            time.sleep(0.1)

    def _scale(self) -> float:
        from .desktop.win import user32

        return (user32.GetDpiForWindow(self.hwnd) or 96) / 96

    def _put(self, x: int, y: int, w: int, h: int) -> None:
        from .desktop.win import user32

        user32.SetWindowPos(self.hwnd, -1, x, y, w, h, 0x0010)  # over everything, without activating it

    def _show(self, on: bool) -> None:
        with self._lock:
            self.shown = on
            if on:
                self.window.evaluate_js("nyenzBar(true)")
                time.sleep(0.12)  # it draws and tells its size first, so it doesn't jump
                self._place()
            else:
                self.window.evaluate_js("nyenzBar(false)")
                self._put(AWAY, AWAY, *self._pixels())

    def _pixels(self) -> tuple[int, int]:
        s = self._scale()
        return round(self.size[0] * s), round(self.size[1] * s)

    def _place(self) -> None:
        """Where the person left it, else the lower right corner. Always wholly on the screen: the lower edge stays, so a question grows upwards."""
        from .desktop.base import fit_rect
        from .desktop.win import work_area_at

        w, h = self._pixels()
        x, bottom = self.settings["bar_x"], self.settings["bar_y"]
        area = work_area_at(x, bottom - 10) if x >= 0 else work_area_at(0, 0)
        if x < 0:
            x, bottom = area[0] + area[2] - w - MARGIN, area[1] + area[3] - MARGIN
        self._put(*fit_rect((x, bottom - h, w, h), area))

    def resize(self, width: int, height: int) -> None:
        with self._lock:
            self.size = max(200, min(700, width)), max(40, min(600, height))
            if self.shown and self.hwnd:
                self._place()

    def drag(self) -> None:
        """Follows the mouse until its button is let go, and remembers the place."""
        if sys.platform != "win32" or not self.hwnd:
            return
        import ctypes
        from ctypes import wintypes

        from .desktop.win import user32

        at, box = wintypes.POINT(), wintypes.RECT()
        user32.GetCursorPos(ctypes.byref(at))
        user32.GetWindowRect(self.hwnd, ctypes.byref(box))
        dx, dy, w, h, moved = at.x - box.left, at.y - box.top, box.right - box.left, box.bottom - box.top, False
        while user32.GetAsyncKeyState(1) & 0x8000 and self.shown:
            user32.GetCursorPos(ctypes.byref(at))
            if moved or abs(at.x - dx - box.left) + abs(at.y - dy - box.top) > 4:
                moved = True
                self._put(at.x - dx, at.y - dy, w, h)
            time.sleep(0.012)
        if moved:
            self.settings.set("bar_x", max(0, at.x - dx))
            self.settings.set("bar_y", max(0, at.y - dy + h))
            self._place()

    def close(self) -> None:
        self.closing = True
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:
                log.info("The small bar was closed already")

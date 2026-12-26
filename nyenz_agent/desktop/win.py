"""The real Windows desktop. Mouse and keyboard go through Freefall's SendInput code; controls are read with UI Automation."""

from __future__ import annotations

import ctypes
import io
import logging
import os
import re
import subprocess
import threading
import time
from ctypes import wintypes
from pathlib import Path

from .. import browsers
from ..freefall._win32 import ensure_dpi_aware
from ..freefall.act.windows import WindowsBackend
from ..freefall.elements import ElementTable, parse_table
from ..freefall.types import DisplayGeometry, Frame
from .base import Box, DesktopError, Look, Win, fit_rect, pick_chat_box, slot_rect

log = logging.getLogger(__name__)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [EnumProc, wintypes.LPARAM]
for _name in ("IsWindow", "IsWindowVisible", "IsIconic", "GetWindowTextLengthW", "SetForegroundWindow", "BringWindowToTop"):
    getattr(user32, _name).argtypes = [wintypes.HWND]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.OpenInputDesktop.restype = wintypes.HANDLE
user32.CloseDesktop.argtypes = [wintypes.HANDLE]
user32.GetUserObjectInformationW.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]



class MonitorInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HANDLE
user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
user32.IsZoomed.argtypes = [wintypes.HWND]
user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HANDLE
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]


def _window_and_area(hwnd: int) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
    r, info = wintypes.RECT(), MonitorInfo(cbSize=ctypes.sizeof(MonitorInfo))
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), ctypes.byref(info))  # 2: the nearest screen
    a = info.rcWork
    return (r.left, r.top, r.right - r.left, r.bottom - r.top), (a.left, a.top, a.right - a.left, a.bottom - a.top)



def work_area_at(x: int, y: int) -> tuple[int, int, int, int]:
    """The free part (left, top, width, height) of the screen that holds this point, or of the nearest one."""
    info = MonitorInfo(cbSize=ctypes.sizeof(MonitorInfo))
    user32.GetMonitorInfoW(user32.MonitorFromPoint(wintypes.POINT(x, y), 2), ctypes.byref(info))
    a = info.rcWork
    return a.left, a.top, a.right - a.left, a.bottom - a.top


def fit_on_screen(hwnd: int, centre: bool = False) -> None:
    """The app's own window is never partly off the screen or under the taskbar."""
    if user32.IsZoomed(hwnd) or user32.IsIconic(hwnd):
        return
    now, area = _window_and_area(hwnd)
    want = fit_rect(now, area, centre)
    if want != now:
        user32.SetWindowPos(hwnd, None, *want, 0x0014)


def is_inside(hwnd: int) -> bool:
    now, area = _window_and_area(hwnd)
    return fit_rect(now, area) == now


CF_UNICODETEXT = 13
# UI Automation numbers (stable, documented)
P_RECT, P_TYPE, P_NAME, P_ENABLED, P_ID, P_HELP, P_PASSWORD, P_OFFSCREEN, P_VALUE, P_FOCUS = (
    30001, 30003, 30005, 30010, 30011, 30013, 30019, 30022, 30045, 30008)
T_BUTTON, T_CHECK, T_COMBO, T_EDIT, T_LINK, T_LISTITEM, T_MENUITEM, T_RADIO, T_TABITEM, T_TEXT, T_TREEITEM, T_SPLIT, T_DOC, T_SLIDER = (
    50000, 50002, 50003, 50004, 50005, 50007, 50011, 50013, 50019, 50020, 50024, 50031, 50030, 50015)
ROLES = {T_BUTTON: "AXButton", T_CHECK: "AXCheckBox", T_COMBO: "AXComboBox", T_EDIT: "AXTextField", T_LINK: "AXLink",
         T_LISTITEM: "AXRow", T_MENUITEM: "AXMenuItem", T_RADIO: "AXRadioButton", T_TABITEM: "AXTab", T_TREEITEM: "AXRow",
         T_SPLIT: "AXMenuButton", T_SLIDER: "AXSlider", T_DOC: "AXTextArea"}
PATTERN_TEXT = 10014
SHELL = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW", "Windows.UI.Core.CoreWindow", "XamlExplorerHostIslandWindow"}


class CursorInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hCursor", wintypes.HANDLE), ("ptScreenPos", wintypes.POINT)]


user32.GetCursorInfo.argtypes = [ctypes.POINTER(CursorInfo)]
user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
user32.LoadCursorW.restype = wintypes.HANDLE
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
SCOPE_DESCENDANTS = 4
FOLDERS = {"downloads": "Downloads", "documents": "Documents", "desktop": "Desktop", "pictures": "Pictures", "videos": "Videos", "music": "Music"}
RUNS_CODE = {".exe", ".bat", ".cmd", ".com", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".msi", ".msix", ".scr", ".reg", ".hta",
             ".lnk", ".url", ".jar", ".py", ".pyw", ".cpl", ".msc"}
BROWSERS = {"brave.exe", "chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "vivaldi.exe"}
_local = threading.local()


def _uia():
    """UI Automation for the current thread."""
    if getattr(_local, "uia", None) is None:
        import comtypes
        import comtypes.client

        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        except OSError:
            pass  # this thread already chose its own way
        module = comtypes.client.GetModule("UIAutomationCore.dll")
        _local.mod = module
        _local.uia = comtypes.client.CreateObject("{ff48dba4-60ef-4201-aa87-54103eef594e}", interface=module.IUIAutomation)
    return _local.uia, _local.mod


_exes: dict[tuple[int, int], tuple[float, str]] = {}


def _exe_for(hwnd: int, pid: int) -> str:
    """The program behind a window. It can't change while the window lives, so Windows is asked once a minute, not every look."""
    now = time.monotonic()
    known = _exes.get((hwnd, pid))
    if known and now - known[0] < 60:
        return known[1]
    if len(_exes) > 300:
        _exes.clear()
    name = _exe_of(pid)
    if name:
        _exes[hwnd, pid] = (now, name)
    return name


def _exe_of(pid: int) -> str:
    handle = kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return ""
    try:
        buffer, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        return Path(buffer.value).name.lower() if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)) else ""
    finally:
        kernel32.CloseHandle(handle)


class WindowsDesktop:
    platform = "windows"

    def __init__(self) -> None:
        ensure_dpi_aware()
        self.backend = WindowsBackend()
        self._apps: list[tuple[str, str]] | None = None

    # ---------------------------------------------------------------- windows
    def _win(self, hwnd: int) -> Win | None:
        if not hwnd or not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd):
            return None
        cloaked = wintypes.DWORD()
        dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4)
        if cloaked.value:
            return None
        length = user32.GetWindowTextLengthW(hwnd)
        title = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title, length + 1)
        rect = wintypes.RECT()
        if dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect)):
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        win = Win(int(hwnd), title.value, "", rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top, bool(user32.IsIconic(hwnd)))
        if pid.value == os.getpid():
            return None  # our own window is never a target
        win.exe = _exe_for(int(hwnd), pid.value)
        return win

    def windows(self) -> list[Win]:
        found: list[Win] = []

        def each(hwnd, _):
            win = self._win(hwnd)
            if win and win.title and win.w > 80 and win.h > 40 and win.title != "Program Manager":
                found.append(win)
            return True

        user32.EnumWindows(EnumProc(each), 0)
        return found

    def window(self, hwnd: int) -> Win | None:
        return self._win(hwnd)

    def foreground(self) -> Win | None:
        return self._win(user32.GetForegroundWindow())

    def focus(self, hwnd: int) -> bool:
        if not user32.IsWindow(hwnd):
            return False
        for attempt in range(4):
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 9)
            if user32.GetForegroundWindow() == hwnd:
                return True
            if attempt:  # Windows lets a program raise a window right after a key press
                from ..freefall.act.events import OSEvent

                self.backend.post(OSEvent("key_down", key="option"))
                user32.SetForegroundWindow(hwnd)
                self.backend.post(OSEvent("key_up", key="option"))
            else:
                user32.SetForegroundWindow(hwnd)
            user32.BringWindowToTop(hwnd)
            for _ in range(10):
                time.sleep(0.05)
                if user32.GetForegroundWindow() == hwnd:
                    return True
        return False

    def work_area(self) -> tuple[int, int, int, int]:
        rect = wintypes.RECT()
        user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)
        return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top

    def place(self, hwnd: int, slot: str) -> None:
        rect = slot_rect(slot, self.work_area())
        if rect:
            user32.ShowWindow(hwnd, 9)
            user32.SetWindowPos(hwnd, None, *rect, 0x0014)
            time.sleep(0.15)

    def fit(self, hwnd: int) -> None:
        """A window that hangs over the edge of the screen comes back inside: a button there can't be pressed."""
        win = self._win(hwnd)
        if win is None or win.minimized or user32.IsZoomed(hwnd):
            return
        monitor = user32.MonitorFromWindow(hwnd, 2)
        info = MonitorInfo(ctypes.sizeof(MonitorInfo))
        if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return
        left, top, right, bottom = info.rcWork.left, info.rcWork.top, info.rcWork.right, info.rcWork.bottom
        edge = 12  # Windows' own invisible frame around a window
        if win.x >= left - edge and win.y >= top - edge and win.x + win.w <= right + edge and win.y + win.h <= bottom + edge:
            return
        w, h = min(win.w, right - left), min(win.h, bottom - top)
        user32.SetWindowPos(hwnd, None, max(left, min(win.x, right - w)), max(top, min(win.y, bottom - h)), w, h, 0x0014)
        time.sleep(0.15)

    def page_box(self, hwnd: int) -> tuple[int, int, int, int] | None:
        """Where the page itself is in a browser window, without the browser's own buttons."""
        found = [i for i in (self._info(e) for e in self._find(hwnd, (T_DOC,))) if i]
        best = max(found, key=lambda i: i["w"] * i["h"], default=None)
        return (best["x"], best["y"], best["w"], best["h"]) if best else None

    # ---------------------------------------------------------------- opening
    def _start_apps(self) -> list[tuple[str, str]]:
        """(name, id) of everything in the Start menu, Store apps included."""
        if self._apps is None:
            _uia()  # makes sure COM is ready on this thread
            import comtypes.client

            shell = comtypes.client.CreateObject("Shell.Application", dynamic=True)
            items = shell.NameSpace("shell:AppsFolder").Items()
            self._apps = [(str(items.Item(i).Name), str(items.Item(i).Path)) for i in range(items.Count)]
        return self._apps

    def _find_app(self, name: str) -> tuple[str, str] | None:
        wanted = re.sub(r"\.exe$", "", name.strip().lower())
        apps = self._start_apps()
        for test in (lambda n: n == wanted, lambda n: n.startswith(wanted), lambda n: wanted in n.split(), lambda n: wanted in n):
            hits = sorted((a for a in apps if test(a[0].lower()) and "uninstall" not in a[0].lower()), key=lambda a: len(a[0]))
            if hits:
                return hits[0]
        return None

    def browsers(self) -> list[dict]:
        return browsers.scan()

    def open(self, target: str, browser: str = "", profile: str = "", timeout: float = 25.0) -> Win:
        """Open a web page, folder, document or app, and return its new window."""
        target = target.strip().strip('"')
        before = {w.hwnd for w in self.windows()}
        front = user32.GetForegroundWindow()
        exe = ""
        web = target == "browser:" or re.match(r"^https?://", target, re.I)
        if web or re.fullmatch(r"[\w-]+(\.[\w-]+)+(/\S*)?", target) and Path(target).suffix.lower() not in RUNS_CODE:
            url = "" if target == "browser:" else target if "://" in target else "https://" + target
            installed = self.browsers()
            chosen = next((b for b in installed if b["id"] == browser), None) or (installed[0] if installed else None)
            if chosen:
                exe = Path(chosen["exe"]).name.lower()
                subprocess.Popen(browsers.command(chosen, url, profile), close_fds=True)
            elif url:
                os.startfile(url)
            else:
                raise DesktopError("I can't find a browser on this computer.")
        elif target.lower() in FOLDERS:
            os.startfile(Path.home() / FOLDERS[target.lower()])
        elif re.match(r"^([a-zA-Z]:[\\/]|\\\\)", target):
            path = Path(target)
            if not path.exists():
                raise DesktopError(f'I can\'t find "{target}" on this computer.')
            if path.suffix.lower() in RUNS_CODE:
                raise DesktopError("For safety I only open documents and folders by their address. Use the app's name instead.")
            os.startfile(path)
        else:
            app = self._find_app(target)
            if app is None:
                raise DesktopError(f'I can\'t find an app called "{target}" in the Start menu.')
            subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + app[1]], close_fds=True)
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            time.sleep(0.25)
            new = [w for w in self.windows() if w.hwnd not in before and (not exe or w.exe == exe)]
            if new:
                time.sleep(0.6)
                biggest = max(new, key=lambda w: w.w * w.h)
                return self._win(biggest.hwnd) or biggest
            now = user32.GetForegroundWindow()
            if now != front and end - time.monotonic() < timeout - 5:  # the app was open already and only came forward
                win = self._win(now)
                if win and (not exe or win.exe == exe):
                    return win
        raise DesktopError(f'"{target}" did not open a window in time.')

    # ---------------------------------------------------------------- reading
    def _find(self, hwnd: int, types: tuple[int, ...], on_screen: bool = True) -> list:
        uia, mod = _uia()
        condition = None
        for t in types:
            one = uia.CreatePropertyCondition(P_TYPE, t)
            condition = one if condition is None else uia.CreateOrCondition(condition, one)
        if on_screen:
            condition = uia.CreateAndCondition(condition, uia.CreatePropertyCondition(P_OFFSCREEN, False))
        cache = uia.CreateCacheRequest()
        for prop in (P_RECT, P_TYPE, P_NAME, P_ENABLED, P_ID, P_HELP, P_PASSWORD, P_VALUE, P_FOCUS):
            cache.AddProperty(prop)
        try:
            root = uia.ElementFromHandle(hwnd)
            found = root.FindAllBuildCache(SCOPE_DESCENDANTS, condition, cache)
            return [found.GetElement(i) for i in range(min(found.Length, 1500))] if found else []
        except Exception as exc:  # the window closed or redrew while it was read
            log.info("Reading a window's controls failed: %s", type(exc).__name__)
            return []

    @staticmethod
    def _info(el) -> dict | None:
        try:
            rect = el.CachedBoundingRectangle
            password = bool(el.CachedIsPassword)
            value = "" if password else str(el.GetCachedPropertyValue(P_VALUE) or "")
            return {"type": el.CachedControlType, "name": str(el.CachedName or ""), "id": str(el.CachedAutomationId or ""),
                    "help": str(el.CachedHelpText or ""), "enabled": bool(el.CachedIsEnabled), "password": password, "value": value,
                    "focus": bool(el.CachedHasKeyboardFocus), "x": rect.left, "y": rect.top, "w": rect.right - rect.left, "h": rect.bottom - rect.top}
        except Exception:
            return None

    def controls(self, hwnd: int) -> list[dict]:
        out = [(self._info(e), e) for e in self._find(hwnd, tuple(ROLES))]
        return [i | {"el": e} for i, e in out if i and i["w"] > 2 and i["h"] > 2]

    @staticmethod
    def press_quietly(control: dict) -> bool:
        """Press through Windows, without the mouse and without bringing the window forward. False: this control can't."""
        _, mod = _uia()
        for pattern, kind, act in ((10000, "IUIAutomationInvokePattern", "Invoke"), (10015, "IUIAutomationTogglePattern", "Toggle"),
                                   (10010, "IUIAutomationSelectionItemPattern", "Select"), (10005, "IUIAutomationExpandCollapsePattern", "Expand")):
            try:
                found = control["el"].GetCurrentPattern(pattern)
                if found:
                    getattr(found.QueryInterface(getattr(mod, kind)), act)()
                    return True
            except Exception:
                continue
        return False

    def look(self, hwnd: int, picture: bool, longest: int = 1280) -> Look:
        """The window's controls in the picture's own coordinates, and the picture itself when wanted."""
        win = self._win(hwnd)
        if win is None:
            raise DesktopError("That window was closed.")
        left, top = max(win.x, self._vx()), max(win.y, self._vy())
        width, height = max(1, win.x + win.w - left), max(1, win.y + win.h - top)
        scale = min(1.0, longest / max(width, height))
        fw, fh = max(1, round(width * scale)), max(1, round(height * scale))
        geometry = DisplayGeometry(0, float(left), float(top), float(width), float(height), 1.0)
        jpeg = self._grab(left, top, width, height, fw, fh) if picture else b""
        frame = Frame(jpeg, fw, fh, time.monotonic(), display=geometry)
        elements, focused, seen = [], None, set()
        for i in self._page_first(win, self.controls(hwnd)):
            if i["type"] == T_DOC and i["h"] > win.h * 0.4 and "chrom" not in i["name"].lower() and win.exe != "notepad.exe":
                continue  # a whole web page is not a control
            el = {"n": len(elements) + 1, "role": ROLES[i["type"]], "title": i["name"], "help": i["help"], "id": i["id"], "value": i["value"],
                  "enabled": i["enabled"], "x": round((i["x"] - left) * scale), "y": round((i["y"] - top) * scale),
                  "w": max(1, round(i["w"] * scale)), "h": max(1, round(i["h"] * scale))}
            if i["password"]:
                el["role"], el["help"] = "AXSecureTextField", "password box: only the person types here"
            key = (el["role"], el["title"], el["x"], el["y"])
            if key in seen or len(elements) >= 300:
                continue
            seen.add(key)
            elements.append(el)
            if i["focus"]:
                focused = el
        table: ElementTable = parse_table({"table": f"t{int(time.monotonic() * 1000)}", "frame_seq": 0, "frame": [fw, fh], "elements": elements})
        return Look(win, table, frame, focused=focused)

    @staticmethod
    def _page_first(win: Win, controls: list[dict]) -> list[dict]:
        """In a browser the page matters: its controls come first; of the browser itself only the address bar and tabs stay."""
        if win.exe not in BROWSERS:
            return controls
        docs = [i for i in controls if i["type"] == T_DOC and i["h"] > win.h * 0.4]
        if not docs:
            return controls
        page = max(docs, key=lambda i: i["w"] * i["h"])

        def inside(i: dict) -> bool:
            x, y = i["x"] + i["w"] / 2, i["y"] + i["h"] / 2
            return page["x"] <= x <= page["x"] + page["w"] and page["y"] <= y <= page["y"] + page["h"]

        return [i for i in controls if inside(i)] + [i for i in controls if not inside(i) and i["type"] in (T_EDIT, T_TABITEM)]

    def _vx(self) -> int:
        return user32.GetSystemMetrics(76)

    def _vy(self) -> int:
        return user32.GetSystemMetrics(77)

    @staticmethod
    def _grab(left: int, top: int, width: int, height: int, fw: int, fh: int) -> bytes:
        import mss
        from PIL import Image

        with mss.mss() as grabber:
            shot = grabber.grab({"left": left, "top": top, "width": width, "height": height})
        image = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        if image.size != (fw, fh):
            image = image.resize((fw, fh), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        image.save(out, "JPEG", quality=82)
        return out.getvalue()

    def page_text(self, hwnd: int) -> str:
        """All text of the page or document in a window, also the part that is scrolled away."""
        uia, mod = _uia()
        best = ""
        docs = self._find(hwnd, (T_DOC,), on_screen=False)
        for doc in sorted(docs, key=lambda d: -((self._info(d) or {"w": 0})["w"]))[:4]:
            try:
                pattern = doc.GetCurrentPattern(PATTERN_TEXT)
                if pattern:
                    text = pattern.QueryInterface(mod.IUIAutomationTextPattern).DocumentRange.GetText(400_000) or ""
                    if len(text) > len(best):
                        best = text
            except Exception:
                continue
        if len(best.strip()) < 3:
            names = [(self._info(e) or {"name": ""})["name"] for e in self._find(hwnd, (T_TEXT, T_EDIT), on_screen=False)]
            best = "\n".join(n for n in names if n)
        return best

    def boxes(self, hwnd: int) -> list[Box]:
        return [Box(i["x"], i["y"], i["w"], i["h"], i["name"] or i["help"] or i["id"], i["value"], i["password"])
                for i in self.controls(hwnd) if i["type"] in (T_EDIT, T_COMBO) and i["enabled"]]

    def chat_box(self, hwnd: int) -> Box | None:
        win = self._win(hwnd)
        return pick_chat_box(self.boxes(hwnd), win) if win else None

    def names(self, hwnd: int) -> list[str]:
        """Names of the buttons and tick boxes on screen (to spot a Stop button or a human check)."""
        found = [self._info(e) for e in self._find(hwnd, (T_BUTTON, T_CHECK, T_SPLIT))]
        frames = [self._info(e) for e in self._find(hwnd, (T_DOC,))]
        return [i["name"] for i in found + frames if i and i["name"]]

    def focused(self) -> dict | None:
        uia, _ = _uia()
        try:
            el = uia.GetFocusedElement()
            rect = el.CurrentBoundingRectangle
            return {"role": ROLES.get(el.CurrentControlType, "AXGroup"), "title": str(el.CurrentName or ""), "password": bool(el.CurrentIsPassword),
                    "x": rect.left, "y": rect.top, "w": rect.right - rect.left, "h": rect.bottom - rect.top}
        except Exception:
            return None

    # ---------------------------------------------------------------- acting
    def post(self, event) -> None:
        try:
            self.backend.post(event)
        except OSError as exc:
            raise DesktopError("Windows didn't accept the click or key. The window may belong to an app that runs as administrator.") from exc

    def pointer(self) -> tuple[int, int]:
        point = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(point))
        return point.x, point.y

    # ---------------------------------------------------------------- watching the person show a job
    @staticmethod
    def modifiers() -> set[str]:
        down = lambda vk: bool(user32.GetAsyncKeyState(vk) & 0x8000)  # noqa: E731
        return {n for n, vks in (("ctrl", (0x11,)), ("alt", (0x12,)), ("shift", (0x10,)), ("win", (0x5B, 0x5C))) if any(down(v) for v in vks)}

    def under_pointer(self, at: tuple[int, int] | None = None) -> dict | None:
        """The control under the mouse. 'win' is None for our own app, the taskbar and the Start menu.

        A control without a name gets 'spot': its place and a small picture of it. 'nth': which one of several with the same name."""
        uia, _ = _uia()
        point = wintypes.POINT(*at) if at else wintypes.POINT()
        if at is None:
            user32.GetCursorPos(ctypes.byref(point))
        top = user32.GetAncestor(user32.WindowFromPoint(point), 2)
        kind = ctypes.create_unicode_buffer(80)
        user32.GetClassNameW(top, kind, 80)
        win = None if kind.value in SHELL else self._win(top)
        hit = {"name": "", "type": 0, "win": win, "last": False, "x": point.x, "y": point.y}
        if win is None:
            return hit
        press, near = self._hand_shown(), ""
        look = self._patch(win, point.x, point.y)  # now, before the press changes the page
        try:
            el, walker = uia.ElementFromPoint(point), uia.ControlViewWalker
            for _ in range(7):
                if el is None:
                    break
                kind_of, name = el.CurrentControlType, str(el.CurrentName or "").strip()
                if kind_of == T_EDIT or (kind_of == T_DOC and not press) or (kind_of in ROLES and kind_of != T_DOC and name):
                    hit.update(name=name, type=kind_of)
                    break
                if kind_of == T_DOC:
                    break
                press = press or kind_of in ROLES
                near = near or name[:80]
                el = walker.GetParentElement(el)
        except Exception:  # the page redrew under the mouse
            return hit
        if point.y < win.y + 50 and hit["name"] in {"Close", "Minimize", "Maximize", "Restore"}:
            return hit | {"win": None}  # the window's own corner buttons are no part of the job
        if not hit["type"]:
            return hit | {"spot": look, "near": near, "press": press or win.exe not in BROWSERS}
        if hit["type"] in (T_BUTTON, T_LINK, T_LISTITEM, T_TREEITEM, T_MENUITEM, T_SPLIT):
            same = sorted((c for c in self.controls(win.hwnd) if c["name"].strip() == hit["name"]), key=lambda c: (c["y"], c["x"]))
            if len(same) > 1:
                hit["last"] = point.y >= max(c["y"] for c in same)
                hit["nth"] = next((n for n, c in enumerate(same, 1) if c["x"] <= point.x <= c["x"] + c["w"] and c["y"] <= point.y <= c["y"] + c["h"]), 0)
        return hit

    @staticmethod
    def _hand_shown() -> bool:
        """The mouse shows a hand: what is under it can be pressed, whatever the page calls it."""
        info = CursorInfo(ctypes.sizeof(CursorInfo))
        return bool(user32.GetCursorInfo(ctypes.byref(info))) and info.hCursor == user32.LoadCursorW(None, 32649)

    def _patch(self, win: Win, x: int, y: int) -> dict | None:
        """A small grey picture around a point, with the point's place in it and in the window."""
        import base64

        w, h = 84, 52
        left, top = max(win.x, min(x - w // 2, win.x + win.w - w)), max(win.y, min(y - h // 2, win.y + win.h - h))
        try:
            image = self._shot(left, top, w, h).convert("L")
        except Exception:
            return None
        out = io.BytesIO()
        image.save(out, "PNG")
        return {"x": left - win.x, "y": top - win.y, "w": win.w, "h": win.h, "px": x - left, "py": y - top, "pic": base64.b64encode(out.getvalue()).decode()}

    @staticmethod
    def _shot(left: int, top: int, w: int, h: int):
        import mss
        from PIL import Image

        with mss.mss() as grabber:
            shot = grabber.grab({"left": left, "top": top, "width": w, "height": h})
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

    def find_picture(self, hwnd: int, spot: dict) -> tuple[int, int] | None:
        """Where the button with this look is now: first at its old place, then anywhere in the window."""
        import base64

        import numpy as np
        from PIL import Image

        from .looks import find_spot

        win = self._win(hwnd)
        if win is None or win.minimized:
            return None
        self.move_away(win)
        want = np.asarray(Image.open(io.BytesIO(base64.b64decode(spot["pic"]))).convert("L"), np.float32)
        have = np.asarray(self._shot(win.x, win.y, win.w, win.h).convert("L"), np.float32)
        at = find_spot(have, want, (spot["px"], spot["py"]), (spot["x"], spot["y"]) if abs(win.w - spot["w"]) < 30 and abs(win.h - spot["h"]) < 30 else None)
        return (win.x + at[0], win.y + at[1]) if at else None

    def move_away(self, win: Win) -> None:
        """The mouse itself can change how a button looks. It waits at the window's edge while the button is searched."""
        from ..freefall.act.events import OSEvent

        self.backend.post(OSEvent("mouse_move", x=win.x + win.w - 6, y=win.y + win.h // 2))
        time.sleep(0.25)

    def typing_box(self) -> dict | None:
        """The box the person types in, with what it held before."""
        uia, _ = _uia()
        try:
            el = uia.GetFocusedElement()
            kind = el.CurrentControlType
            win = self._win(user32.GetForegroundWindow())
            if kind not in (T_EDIT, T_COMBO, T_DOC) or (kind == T_DOC and win and win.exe in BROWSERS):
                return None
            time.sleep(0.05)
            box = {"key": tuple(el.GetRuntimeId() or ()), "name": str(el.CurrentName or ""), "type": kind, "password": bool(el.CurrentIsPassword), "win": win, "el": el}
        except Exception:
            return None
        return box | {"before": "" if box["password"] else self.box_value(box)}

    def box_value(self, box: dict) -> str:
        _, mod = _uia()
        if box["password"]:
            return ""
        try:
            value = str(box["el"].GetCurrentPropertyValue(P_VALUE) or "")
            if not value:
                pattern = box["el"].GetCurrentPattern(PATTERN_TEXT)
                value = pattern.QueryInterface(mod.IUIAutomationTextPattern).DocumentRange.GetText(50_000) if pattern else ""
            return value or ""
        except Exception:
            return ""

    def origin(self, win: Win) -> dict:
        """How to open this window again: {'name', 'what', and for a web page 'browser' and 'profile'}."""
        if win.exe in BROWSERS:
            url = next((c["value"].strip() for c in self.controls(win.hwnd) if c["type"] == T_EDIT and "address" in c["name"].lower()), "")
            if url and "://" not in url:
                url = ("http://" if re.match(r"(localhost|127\.|192\.168\.|10\.)", url) else "https://") + url
            b = next((b for b in self.browsers() if Path(b["exe"]).name.lower() == win.exe), None)
            found = {"what": url if re.match(r"https?://[^\s/]+", url) else "browser:"}
            if b:
                found["browser"] = b["id"]
                profile = next((p["folder"] for p in b["profiles"] if f" - {p['name']} - " in win.title), "")
                found |= {"profile": profile} if profile else {}
            site = re.sub(r"^https?://(www\.)?", "", found["what"]).split("/")[0].split(":")[0]
            return found | {"name": site or "Browser"}
        name = re.split(r"\s[-\u2013\u2014]\s", win.title)[-1].strip() or win.exe.removesuffix(".exe")
        if self._find_app(name) is None:
            stem = win.exe.removesuffix(".exe")
            name = stem if self._find_app(stem) else name
        return {"name": name, "what": name}

    # ---------------------------------------------------------------- clipboard
    def _clipboard(self):
        for _ in range(40):
            if user32.OpenClipboard(None):
                return
            time.sleep(0.05)
        raise DesktopError("Another app is holding the clipboard. Try again.")

    def get_clipboard(self) -> str | None:
        self._clipboard()
        try:
            handle = user32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                return None
            pointer = kernel32.GlobalLock(handle)
            try:
                return ctypes.wstring_at(pointer) if pointer else None
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()

    def set_clipboard(self, text: str) -> None:
        data = (text.replace("\r\n", "\n").replace("\n", "\r\n") + "\0").encode("utf-16-le")
        self._clipboard()
        try:
            user32.EmptyClipboard()
            handle = kernel32.GlobalAlloc(0x0002, len(data))
            pointer = kernel32.GlobalLock(handle)
            ctypes.memmove(pointer, data, len(data))
            kernel32.GlobalUnlock(handle)
            if not user32.SetClipboardData(CF_UNICODETEXT, handle):
                raise DesktopError("I couldn't copy the text.")
        finally:
            user32.CloseClipboard()

    def set_clipboard_files(self, paths: list[str]) -> None:
        """Files, the way Explorer copies them. Pasted into a chat they are attached."""
        head = (20).to_bytes(4, "little") + bytes(12) + (1).to_bytes(4, "little")  # where the names start, no point, wide letters
        data = head + ("\0".join(paths) + "\0\0").encode("utf-16-le")
        self._clipboard()
        try:
            user32.EmptyClipboard()
            handle = kernel32.GlobalAlloc(0x0042, len(data))
            pointer = kernel32.GlobalLock(handle)
            ctypes.memmove(pointer, data, len(data))
            kernel32.GlobalUnlock(handle)
            if not user32.SetClipboardData(15, handle):
                raise DesktopError("I couldn't copy the file.")
        finally:
            user32.CloseClipboard()

    # ---------------------------------------------------------------- the computer itself
    def locked(self) -> bool:
        handle = user32.OpenInputDesktop(0, False, 0x0001)
        if not handle:
            return True
        try:
            name, needed = ctypes.create_unicode_buffer(64), wintypes.DWORD()
            user32.GetUserObjectInformationW(handle, 2, name, 128, ctypes.byref(needed))
            return name.value.lower() != "default"
        finally:
            user32.CloseDesktop(handle)

    def keep_awake(self, on: bool) -> None:
        # must be called from the same (runner) thread each time
        kernel32.SetThreadExecutionState(ctypes.c_uint(0x80000000 | (0x3 if on else 0)))

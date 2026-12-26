"""A pretend computer and a pretend brain, so everything but Windows itself is tested on any system."""

from __future__ import annotations

import threading
import time

from nyenz_agent.brains import BrainError, Reply
from nyenz_agent.desktop.base import Box, DesktopError, Look, Win, pick_chat_box, slot_rect
from nyenz_agent.freefall.elements import parse_table
from nyenz_agent.freefall.types import DisplayGeometry, Frame


class Page:
    def __init__(self, hwnd: int, target: str) -> None:
        self.win = Win(hwnd, f"{target} - Brave", "brave.exe", 0, 0, 1000, 800)
        self.target, self.draft, self.lines = target, "", ["New chat", "How can I help?"]
        self.check = self.signed_out = self.dead_send = False
        self.pending: list[str] = []
        self.ready_at = 0.0
        self.buttons: list[tuple[str, str, int, int]] = []  # role, name, x, y
        self.clicked: list[str] = []
        self.asked: list[str] = []
        self.extras: list[tuple[str, int, int, object]] = []  # name, x, y, what a click does
        self.popup = ""  # a pop-up in the way, closed by the button with this name

    def answer(self, question: str) -> str:
        return f"Answer {len(self.asked)} from {self.target}\nabout {question[:30]}"


class FakeDesktop:
    platform = "windows"

    def __init__(self) -> None:
        self.pages: dict[int, Page] = {}
        self.front = 0
        self.clip: str | None = "what the person had copied"
        self.is_locked = False
        self.awake: list[bool] = []
        self.on_open = lambda _p: None
        self.mouse = (0, 0)
        self.held: set[str] = set()
        self.keys: list[str] = []
        self.password_focus = False
        self.installed = [{"id": "brave", "name": "Brave", "exe": "brave.exe", "profiles": [
            {"folder": "Default", "name": "Nyenz"}, {"folder": "Profile 1", "name": "GE Solutions"}]},
                          {"id": "edge", "name": "Microsoft Edge", "exe": "msedge.exe", "profiles": []}]
        self.opened: list[tuple[str, str, str]] = []
        self.slow_paste = 0.0  # the program fetches the copied text this much later

    # windows
    def open(self, target, browser="", profile="", timeout=25.0):
        if target == "missing":
            raise DesktopError('I can\'t find an app called "missing" in the Start menu.')
        self.opened.append((target, browser, profile))
        page = Page(len(self.pages) + 1, target)
        self.pages[page.win.hwnd] = page
        self.on_open(page)
        self.front = page.win.hwnd
        return page.win

    def fit(self, hwnd):
        pass

    def page_box(self, _hwnd):
        return None

    def press_quietly(self, control):
        page = next(p for p in self.pages.values() if any(x[0] == control["name"] for x in p.extras))
        self.quiet_presses = [*getattr(self, "quiet_presses", []), control["name"]]
        next(x[3] for x in page.extras if x[0] == control["name"])()
        return True

    def set_clipboard_files(self, paths):
        self.clip = "\n".join("FILE " + p.replace("\\", "/").split("/")[-1] for p in paths)

    # the person showing a job
    hit = None
    box = None
    mods: set = set()

    def modifiers(self):
        return set(self.mods)

    def under_pointer(self, _at=None):
        return {"last": False, "type": 50000, "win": self.foreground(), **self.hit} if self.hit else None

    def typing_box(self):
        return {"key": (1,), "type": 50004, "password": False, "win": self.foreground(), "before": "", **self.box} if self.box else None

    def box_value(self, _box):
        return (self.box or {}).get("value", "")

    def origin(self, win):
        return {"name": self.pages[win.hwnd].target, "what": self.pages[win.hwnd].target}

    def browsers(self):
        return self.installed

    def windows(self):
        return sorted((p.win for p in self.pages.values()), key=lambda w: w.hwnd != self.front)  # the front one first, as Windows does

    def window(self, hwnd):
        page = self.pages.get(hwnd)
        if page:
            page.win.title = "Just a moment..." if page.check else getattr(page, "title", "") or f"{page.target} - Brave"
        return page.win if page else None

    def foreground(self):
        return self.window(self.front)

    def focus(self, hwnd):
        self.front = hwnd if hwnd in self.pages else self.front
        return hwnd in self.pages

    def work_area(self):
        return 0, 0, 1000, 800

    def place(self, hwnd, slot):
        x, y, w, h = slot_rect(slot, (0, 0, 1000, 800))
        win = self.pages[hwnd].win
        win.x, win.y, win.w, win.h = x, y, w, h

    # reading
    def _tick(self, page):
        if page.pending and time.monotonic() >= page.ready_at:
            page.lines.append(page.pending.pop(0))
            page.ready_at = time.monotonic() + 0.02

    def page_text(self, hwnd):
        page = self.pages[hwnd]
        self._tick(page)
        if page.check:
            return "Verify you are human by completing the action below."
        if page.signed_out:
            return getattr(page, "words", "") or "Welcome back\nLog in\nSign up"
        return "\n".join([*page.lines, page.draft, "Chats can make mistakes."])

    def boxes(self, hwnd):
        page = self.pages[hwnd]
        if page.check or page.signed_out or page.popup:
            return []
        w = page.win
        return [Box(w.x + 20, w.y + w.h - 90, w.w - 40, 50, "Message", page.draft)]

    def chat_box(self, hwnd):
        return pick_chat_box(self.boxes(hwnd), self.pages[hwnd].win)

    def names(self, hwnd):
        return ["Stop generating"] if self.pages[hwnd].pending else ["Send"]

    def controls(self, hwnd):
        page = self.pages[hwnd]
        rows = [(page.popup, 500, 300, None)] * bool(page.popup) + page.extras 
        rows = [(*row, 50000) for row in rows] + [(n, x, y, None, 50004 if r == "AXTextField" else 50000) for r, n, x, y in page.buttons]
        return [{"name": n, "x": x, "y": y, "w": 100, "h": 40, "enabled": True, "type": t} for n, x, y, _f, t in rows]

    def focused(self):
        return {"role": "AXTextField", "title": "Message", "password": self.password_focus}

    def look(self, hwnd, picture, longest=1280):
        page = self.pages[hwnd]
        els = [{"n": n, "role": role, "title": name, "x": x, "y": y, "w": 100, "h": 40} for n, (role, name, x, y) in enumerate(page.buttons, 1)]
        table = parse_table({"table": "t", "frame_seq": 0, "frame": [1000, 800], "elements": els})
        return Look(page.win, table, Frame(b"x", 1000, 800, 0, display=DisplayGeometry(0, 0, 0, 1000, 800, 1)))

    # acting
    def post(self, e):
        page = self.pages.get(self.front)
        if e.kind == "mouse_down":
            self.mouse = (e.x, e.y)
            for _role, name, x, y in page.buttons if page else []:
                if x <= e.x < x + 100 and y <= e.y < y + 40:
                    page.clicked.append(name)
            for name, x, y, run in list(page.extras) if page else []:
                if x <= e.x < x + 100 and y <= e.y < y + 40:
                    page.clicked.append(name)
                    run()
            if page and page.popup and 500 <= e.x < 600 and 300 <= e.y < 340:
                page.clicked.append(page.popup)
                page.popup = ""
        elif e.kind == "key_down":
            self.held.add(e.key)
            if e.key == "v" and "control" in self.held:
                if self.slow_paste:
                    threading.Timer(self.slow_paste, self._fetch, [page]).start()
                else:
                    self._fetch(page)
            elif e.key == "return" and page and page.draft and not page.dead_send:
                page.asked.append(page.draft)
                page.lines.append(page.draft)
                page.pending = page.answer(page.draft).split("\n")
                page.draft, page.ready_at = "", time.monotonic() + 0.05
            self.keys.append("+".join(sorted(self.held)))
        elif e.kind == "key_up":
            self.held.discard(e.key)
        elif e.kind == "unicode" and page:
            page.draft += e.text

    def _fetch(self, page):
        page.draft += (self.clip or "").replace("\r\n", "\n")

    def pointer(self):
        return self.mouse

    def get_clipboard(self):
        return self.clip

    def set_clipboard(self, text):
        self.clip = text

    def locked(self):
        return self.is_locked

    def keep_awake(self, on):
        self.awake.append(on)


class FakeBrain:
    local, id, name = True, "local", "Pretend brain"

    def __init__(self, replies):
        self.replies, self.seen = list(replies), []

    def ready(self):
        return ""

    def ask(self, system, user, image="", rules="", max_tokens=160):
        self.seen.append(user)
        if not self.replies:
            raise BrainError("nothing left to say")
        return Reply(self.replies.pop(0), 0.1)

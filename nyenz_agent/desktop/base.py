"""Shared, system-free pieces."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..freefall.elements import ElementTable


class DesktopError(Exception):
    """Something on the screen didn't work. The message is plain words for the person."""


class StopRun(Exception):
    """The person stopped the task."""


@dataclass
class Win:
    hwnd: int
    title: str
    exe: str  # "brave.exe"
    x: int = 0
    y: int = 0
    w: int = 0
    h: int = 0
    minimized: bool = False


@dataclass
class Box:
    """A place to type, in real screen pixels."""

    x: int
    y: int
    w: int
    h: int
    name: str = ""
    value: str = ""
    password: bool = False

    @property
    def centre(self) -> tuple[int, int]:
        return self.x + self.w // 2, self.y + self.h // 2


@dataclass
class Look:
    """One look at one window: its controls and (when asked for) its picture."""

    win: Win
    table: ElementTable
    frame: object | None = None  # freefall Frame
    text: str = ""
    focused: dict | None = None
    extra: dict = field(default_factory=dict)


SLOTS = ("left", "right", "full", "as_is")


def fit_rect(window: tuple[int, int, int, int], area: tuple[int, int, int, int], centre: bool = False) -> tuple[int, int, int, int]:
    """Where a window (left, top, width, height) must go so all of it is inside the free part of the screen."""
    x, y, w, h = window
    left, top, width, height = area
    w, h = min(w, width), min(h, height)
    if centre:
        return left + (width - w) // 2, top + (height - h) // 2, w, h
    return max(left, min(x, left + width - w)), max(top, min(y, top + height - h)), w, h


def slot_rect(slot: str, area: tuple[int, int, int, int]) -> tuple[int, int, int, int] | None:
    """'left', 'right', 'full', or 'grid:2/5' (second of five) inside the free screen area."""
    x, y, w, h = area
    if slot == "left":
        return x, y, w // 2, h
    if slot == "right":
        return x + w // 2, y, w - w // 2, h
    if slot == "full":
        return x, y, w, h
    if slot.startswith("grid:"):
        index, count = (int(n) for n in slot[5:].split("/"))
        cols = 1 if count == 1 else 2 if count <= 4 else 3
        rows = -(-count // cols)
        i = index - 1
        cw, rh = w // cols, h // rows
        return x + (i % cols) * cw, y + (i // cols) * rh, cw, rh
    return None


def pick_chat_box(boxes: list[Box], win: Win) -> Box | None:
    """The message box of a chat page: a wide typing box in the lower part of the page, never a password or address bar."""
    best, best_score = None, 0.0
    for box in boxes:
        if box.password or box.w < 120 or box.h < 12:
            continue
        name = box.name.lower()
        if any(word in name for word in ("address and search", "address bar", "search or enter address", "find in page")):
            continue
        middle = (box.y + box.h / 2 - win.y) / max(1, win.h)
        if middle < 0.12:  # browser bars live up there
            continue
        score = box.w / max(1, win.w) + middle
        if any(word in name for word in ("message", "ask", "prompt", "chat", "write", "talk", "reply", "type")):
            score += 1.0
        if "search" in name:
            score -= 0.8
        if score > best_score:
            best, best_score = box, score
    return best

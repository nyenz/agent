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


def fit_rect(window: tuple[int, int, int, int], area: tuple[int, int, int, int], centre: bool = False) -> tuple[int, int, int, int]:
    """Where a window (left, top, width, height) must go so all of it is inside the free part of the screen."""
    x, y, w, h = window
    left, top, width, height = area
    w, h = min(w, width), min(h, height)
    if centre:
        return left + (width - w) // 2, top + (height - h) // 2, w, h
    return max(left, min(x, left + width - w)), max(top, min(y, top + height - h)), w, h


def slot_rect(slot: str, area: tuple[int, int, int, int]) -> tuple[int, int, int, int] | None:
    """'left', 'right', 'full', a quarter ('top-left'), a third ('third-2'), 'grid:2/5' (second of five) or 'grid:2/5@left' (in that half)."""
    x, y, w, h = area
    if "@" in slot:
        slot, half = slot.split("@")
        x, y, w, h = slot_rect(half, area)
    if slot in {"top-left", "top-right", "bottom-left", "bottom-right"}:
        i = ("top-left", "top-right", "bottom-left", "bottom-right").index(slot) + 1
        return slot_rect(f"grid:{i}/4", (x, y, w, h))
    if slot.startswith("third-"):
        return x + (int(slot[6:]) - 1) * (w // 3), y, w // 3, h
    if slot == "left":
        return x, y, w // 2, h
    if slot == "right":
        return x + w // 2, y, w - w // 2, h
    if slot == "full":
        return x, y, w, h
    if slot.startswith("grid:"):
        index, count = (int(n) for n in slot[5:].split("/"))
        cols = 1 if count == 1 else 2 if count <= 4 else 3
        if w < h * 1.1:  # a narrow place, such as half a screen
            cols = 1 if count <= 3 else 2
        rows = -(-count // cols)
        i = index - 1
        rh = h // rows
        in_row = count - cols * (rows - 1) if i // cols == rows - 1 else cols  # the last row fills the width
        cw = w // in_row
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

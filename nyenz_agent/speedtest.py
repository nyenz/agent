"""Five small jobs with known answers: how fast is each brain on this laptop, and does it press the right thing?

Nothing is clicked. The screens are drawn by this file, so the test is the same every time and shows nothing private.
"""

from __future__ import annotations

import io
import time

from .agent import ask_for
from .brains import BrainError
from .desktop.base import Look, Win
from .freefall.commands import NORM1000, Command, parse_all
from .freefall.elements import parse_table
from .freefall.types import Frame

W, H = 1000, 640


def _screen(controls: list[tuple[str, str, int, int, int, int]], title: str) -> tuple[Look, bytes]:
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (W, H), "#f4f2ec")
    draw = ImageDraw.Draw(image)
    font, small = ImageFont.load_default(24), ImageFont.load_default(20)
    draw.rectangle((0, 0, W, 54), fill="#2b3440")
    draw.text((20, 13), title, font=font, fill="white")
    elements = []
    for n, (role, name, x, y, w, h) in enumerate(controls, 1):
        field = role == "AXTextField"
        draw.rounded_rectangle((x, y, x + w, y + h), 8, fill="white" if field else "#d8562a", outline="#8a8a8a", width=2)
        draw.text((x + 14, y + h / 2 - 12), name, font=small, fill="#777777" if field else "white")
        elements.append({"n": n, "role": role, "title": name, "x": x, "y": y, "w": w, "h": h})
    out = io.BytesIO()
    image.save(out, "JPEG", quality=85)
    table = parse_table({"table": "t", "frame_seq": 0, "frame": [W, H], "elements": elements})
    return Look(Win(1, title, "app.exe", 0, 0, W, H), table), out.getvalue()


SHOP = [("AXTextField", "Search products", 40, 90, 600, 50), ("AXButton", "Search", 660, 90, 130, 50), ("AXButton", "Cart", 830, 90, 120, 50),
        ("AXButton", "Settings", 40, 540, 160, 56), ("AXButton", "Help", 230, 540, 120, 56)]
CHAT = [("AXButton", "New chat", 40, 90, 170, 50), ("AXTextField", "Message", 40, 540, 760, 60), ("AXButton", "Send", 830, 540, 120, 60)]
FILES = [("AXButton", "Upload", 40, 100, 150, 54), ("AXButton", "New folder", 230, 100, 180, 54), ("AXButton", "Sort", 450, 100, 110, 54)]


def _hits(cmd: Command, control: tuple) -> bool:
    _, _, x, y, w, h = control
    if cmd.verb in {"el_press", "el_focus", "el_type"}:
        return cmd.args["element"]["x"] == x and cmd.args["element"]["y"] == y
    return cmd.verb in {"click", "double"} and x <= cmd.args["x"] <= x + w and y <= cmd.args["y"] <= y + h


JOBS = [
    ("Press the right button", "Open the settings.", SHOP, "My shop", False, lambda c: any(_hits(x, SHOP[3]) for x in c[:1])),
    ("Type in the right box", 'Type "red shoes" in the search box.', SHOP, "My shop", False,
     lambda c: any(x.verb == "el_type" and "red shoes" in x.args["text"].lower() and _hits(x, SHOP[0]) for x in c)
     or (any(_hits(x, SHOP[0]) for x in c) and any(x.verb == "type" and "red shoes" in x.args["text"].lower() for x in c))),
    ("Pick one from a list", "Make a new folder.", FILES, "Files", False, lambda c: any(_hits(x, FILES[1]) for x in c[:1])),
    ("Find a button in a picture", 'Click the "Cart" button.', SHOP, "My shop", True, lambda c: any(_hits(x, SHOP[2]) for x in c[:1])),
    ("Find a box in a picture", "Click the Message box.", CHAT, "Chat", True, lambda c: any(_hits(x, CHAT[1]) for x in c[:1])),
]


def run(brain, progress=lambda _done, _rows: None, stopped=lambda: False) -> dict:
    """Test one brain. Picture jobs hide the control list, so the brain must really look."""
    rows: list[dict] = []
    warm = None
    started = time.monotonic()
    try:
        brain.ask("Reply with one word.", "Say ready.", max_tokens=8)  # loading the model is timed on its own
        warm = time.monotonic() - started
    except BrainError as exc:
        return {"brain": brain.name, "id": brain.id, "error": str(exc), "rows": [], "at": time.time()}
    for name, task, controls, title, picture, right in JOBS:
        if stopped():
            return {"brain": brain.name, "id": brain.id, "error": "Stopped.", "rows": rows, "at": time.time()}
        look, jpeg = _screen(controls, title)
        shown = Look(look.win, parse_table({"table": "t", "frame_seq": 0, "frame": [W, H], "elements": []})) if picture else look
        image = Frame(jpeg, W, H, 0).data_url() if picture else ""
        try:
            reply = brain.ask(*ask_for(brain, task, [], [], shown, {}, image))
            commands = [c for c in parse_all(reply.text, width=W, height=H, space=NORM1000, elements=shown.table) if isinstance(c, Command)]
            rows.append({"job": name, "picture": picture, "seconds": round(reply.seconds, 1), "right": bool(commands and right(commands)),
                         "said": reply.text.strip()[:120], "tokens": reply.tokens_in + reply.tokens_out})
        except BrainError as exc:
            rows.append({"job": name, "picture": picture, "seconds": None, "right": False, "said": str(exc), "tokens": 0})
        progress(len(rows), rows)
    good = [r["seconds"] for r in rows if r["seconds"] is not None]
    pick = lambda pics: [r["seconds"] for r in rows if r["picture"] is pics and r["seconds"] is not None]  # noqa: E731
    mean = lambda v: round(sum(v) / len(v), 1) if v else None  # noqa: E731
    return {"brain": brain.name, "id": brain.id, "error": "" if good else rows[0]["said"], "rows": rows, "right": sum(r["right"] for r in rows), "of": len(rows),
            "average": mean(good), "plain": mean(pick(False)), "picture": mean(pick(True)), "loading": round(warm, 1), "at": time.time()}

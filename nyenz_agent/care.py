"""When something unexpected is in the way: known pop-ups first, then one look by the AI, and only then the person."""

from __future__ import annotations

import logging
import re

from . import agent
from .brains import BrainError
from .desktop.base import DesktopError, Win
from .freefall.commands import Command, describe_command, parse_all

log = logging.getLogger(__name__)
CLICKABLE = {50000, 50005, 50011, 50031}  # button, link, menu item, split button
# Answers that only close something. Nothing here agrees, sends, buys or signs in.
_HARMLESS = re.compile(
    r"^(not now|no,? thanks?|no thank you|maybe later|dismiss|got it|skip for now|skip tour|remind me later|ask me later|reject all"
    r"|reject (?:optional|non-essential)(?: cookies)?|(?:only )?necessary(?: cookies)? only|only necessary(?: cookies)?|decline (?:all|optional cookies))[.!]?$", re.I)
# Small windows of the browser itself. They have only a cross.
_WITH_CROSS = re.compile(r"^(restore pages\??|(?:save|update) (?:your )?password\??.*|translate (?:this )?page\??.*|.* wants to|show notifications)$", re.I)
_NOTE = re.compile(
    r"(?:pop-?\s?up|\basks?\b|\bappears?\b|\bcomes\b|\bshows?\b|\bsays?\b|\bbanner\b)[^.\n]*?(?<!not )(?<!n't )"
    r"\b(?:press|click|choose)\s+(?:on\s+)?[\"\u201c']?([^\"\u201d'.,;\n]{1,40})", re.I)


def wanted(note: str) -> list[str]:
    """Button names from the person's note: 'If a pop-up asks to save the password, press Never.' gives ['never']."""
    return [re.sub(r"\s+(button|to close.*|and .*|if .*|when .*)$", "", m.strip(), flags=re.I).lower() for m in _NOTE.findall(note or "")]


def popup_button(controls: list[dict], win: Win, note: str = "", known: bool = True) -> dict | None:
    """The button that closes what is in the way, or None. The person's own note comes first."""
    buttons = [c for c in controls if c["enabled"] and c["name"].strip() and c.get("type", 50000) in CLICKABLE]
    names = wanted(note)
    for b in buttons:
        if b["name"].strip().lower() in names:
            return b
    if not known:
        return None
    for b in buttons:
        if _HARMLESS.match(b["name"].strip()):
            return b
    if any(_WITH_CROSS.match(c["name"].strip()) for c in controls):
        for b in buttons:  # never the cross of the window or of a tab: those sit in the top strip
            if b["name"].strip().lower() == "close" and b["y"] > win.y + 0.07 * win.h:
                return b
    return None


def clear_popups(ctx, win: Win | None, note: str = "") -> str:
    """Close one pop-up when there is one. Returns the name of the button that was pressed."""
    if win is None:
        return ""
    b = popup_button(ctx.desk.controls(win.hwnd), win, note, ctx.settings["close_popups"])
    if b is None:
        return ""
    agent.to_front(ctx, win)
    agent.Hands(ctx).click_at(b["x"] + b["w"] // 2, b["y"] + b["h"] // 2)
    ctx.log(f'Closed a pop-up with "{b["name"].strip()[:40]}"')
    ctx.sleep(0.8)
    return b["name"].strip()


SYSTEM = """You watch over a helper that works in a Windows window. Something unexpected stopped it. You see its job, the problem and the controls of the window. Reply
with exactly ONE line.

press #N           press the control that gets past what is in the way: Close, Not now, Skip, Back, OK
press escape       close a menu or a box
press alt+left     go back one page, when this is the wrong page
wait 3000          the page is still loading
say "what you see" a person must help. Say in one short sentence what is on the screen.

Never press anything that sends, buys, deletes, signs in or agrees to terms. When you are not sure, use say."""


def _rules(look) -> str:
    numbers = [f'"{n}"'
               for n, e in list(look.table.elements.items())[: agent.LOCAL_CONTROLS] if e.get("enabled") is not False and e["role"] != "AXSecureTextField"]
    options = ['"press escape"', '"press alt+left"', '"wait 3000"', '"say \\"" [^"\\\\\\x00-\\x1F]{1,160} "\\""'] + (['"press #" n'] if numbers else [])
    return "root ::= " + " | ".join(options) + (f"\nn ::= {' | '.join(numbers)}" if numbers else "")


def think(ctx, job: str, problem: str, win: Win, note: str = "") -> bool:
    """One look by the AI. True: it did something and the step may be tried again. What it saw is kept for the person."""
    looks: dict = {}

    def make(brain):
        picture = not brain.local and getattr(ctx.desk, "pictures", True)
        look = ctx.desk.look(win.hwnd, picture=picture)
        if brain.local and len(look.table) < 4 and getattr(ctx.desk, "pictures", True):
            picture, look = True, ctx.desk.look(win.hwnd, picture=True, longest=768)
        looks["now"] = look
        lines = [re.sub(r" @-?\d+,-?\d+$", "", line) for line in look.table.lines(limit=agent.LOCAL_CONTROLS)]
        said = f"The user's note: {note}\n" if note else ""
        user = f'Job: {job}\nProblem: {problem}\n{said}Window: "{look.win.title[:80]}"\n' + "\n".join(lines) + "\nYour line:"
        return SYSTEM, user, look.frame.data_url() if picture else "", _rules(look)

    ctx.status("Something unexpected. Looking at the screen")
    try:
        reply, brain = ctx.brains.ask(make)
    except BrainError:
        return False  # no brain here: the person is asked straight away
    look, hands = looks["now"], agent.Hands(ctx)
    ctx.took(brain.name, reply.seconds)
    size = (look.table.width, look.table.height)
    for cmd in parse_all(reply.text, width=size[0], height=size[1], elements=look.table)[:1]:
        if not isinstance(cmd, Command):
            return False
        if cmd.verb == "say":
            ctx.run["seen"] = cmd.args["text"][:200]
            return False
        if cmd.verb == "wait":
            ctx.sleep(3)
            return True
        if cmd.verb not in {"press", "el_press"} or hands.judge(cmd, look).action != "allow":
            ctx.run["seen"] = f"I thought of this, but it needs your yes: {agent.wish(cmd)}"
            return False
        ctx.log(f"The AI looked and chose: {describe_command(cmd)[:120]}")
        agent.act(ctx, hands, cmd, look)
        ctx.sleep(1)
        return True
    return False


def get_past(ctx, step: dict, job: str, problem: str) -> bool:
    """Called once when a step failed. True: something was cleared, so the step is worth one more try."""
    hwnd = ctx.windows.get(step.get("window", ""))
    try:
        win = ctx.desk.window(hwnd) if hwnd else agent.front_window(ctx)
        if win is None:
            return False
        agent.look_for_person(ctx, win)
        if clear_popups(ctx, win, step.get("note", "")):
            return True
        if step.get("spot"):
            return False  # nobody knows its name, so the AI could only guess another button
        return step["kind"] != "do" and think(ctx, job, problem, win, step.get("note", ""))
    except DesktopError as exc:
        log.info("Getting past a problem failed: %s", exc)
        return False

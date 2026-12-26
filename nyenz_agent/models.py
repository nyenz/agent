"""Which model a chat page uses, and changing it: 'Sonnet 5.6' with effort 'High'. Works by the names on the page's own menu, so a new model needs no update."""

from __future__ import annotations

import re
import time

from . import agent
from .store import data_dir, read_json, write_json

BUTTONS = (50000, 50003, 50011, 50031)
ITEMS = (50000, 50002, 50003, 50005, 50007, 50011, 50013, 50024)
_NAME = re.compile(r"\b(sonnet|opus|haiku|fable|mythos|claude|chatgpt|gpt|gemini|flash|pro|thinking|instant|auto|fast|expert"
                   r"|deepseek|deepthink|qwen|grok|kimi|o\d)\b", re.I)
_LABEL = re.compile(r"\b(?:model|mode) (?:selector|picker)\b|\b(?:select|choose|change|switch|current) (?:a |the )?(?:model|mode)\b", re.I)
_NOT = re.compile(r"\b(upgrade|offer|learn|get|try|share|settings|new|search|copy|send|plan|free|voice|menu for|options)\b", re.I)
_MORE = re.compile(r"^(more models|other models|legacy models|more|all models)\b", re.I)
EFFORTS = ("Low", "Medium", "High", "Extra high", "Max", "Light", "Standard", "Extended", "Heavy")
_EFFORT = re.compile(r"[\s,·:-]+(low|medium|extra high|high|max|light|standard|extended|heavy)(?: effort)?$", re.I)
KNOWN = {"claude.ai": ["Sonnet 5.6", "Opus 5.6", "Haiku 5.5", "Fable 5.2"]}


def words(text: str) -> list[str]:
    return re.findall(r"[a-z]+|\d+(?:\.\d+)*", text.lower())


def model_button(controls: list[dict], win, box=None) -> dict | None:
    """The button that shows the model: beside the message box, or at the top of the page. A chat in the side list that is called 'Gemini' is not it."""
    best, best_score = None, 2.5
    for c in controls:
        name = c["name"].strip()
        if c.get("type", 50000) not in BUTTONS or not c["enabled"] or not 1 < len(name) < 90:
            continue
        label, named = bool(_LABEL.search(name)), bool(_NAME.search(name)) and len(name) < 45
        if not (label or named) or (_NOT.search(name) and not label):
            continue
        y = c["y"] + c["h"] / 2
        beside = box is not None and box.y - 70 <= y <= box.y + box.h + 90 and c["x"] + c["w"] > box.x - 40
        top = y - win.y < 190 and re.match(r"(chatgpt|claude|gemini|gpt|grok|qwen|deepseek)\b", name, re.I)
        score = 3.0 * label + 2.0 * named + 2.0 * beside + 2.0 * bool(top)
        if score > best_score:
            best, best_score = c, score
    return best


def split(name: str) -> tuple[str, str]:
    """'Model selector, current model is GPT-5 High' -> ('GPT-5', 'High')."""
    text = re.sub(r"\s+", " ", name).strip()
    said = re.search(r"(?:model|mode)(?: selector| picker)?\s*(?:,? ?current(?:ly)?(?: model| mode)? ?(?:is)?|is|:|,)\s*(.+)$", text, re.I)
    text = said[1].strip() if said else re.sub(_LABEL, "", text).strip(" ,:")
    found = _EFFORT.search(text)
    return (text[: found.start()].strip(" ,·:-"), found[1].capitalize()) if found else (text, "")


def current(desk, win) -> tuple[str, str]:
    """(model, effort) as the page shows it. ('', '') when it shows none."""
    b = model_button(desk.controls(win.hwnd), win, desk.chat_box(win.hwnd))
    return split(b["name"]) if b else ("", "")


def fits(name: str, wanted: str, start: bool = False) -> bool:
    """Does this menu line or button mean the wanted model? 'Sonnet 5.6 Most efficient' does for 'Sonnet 5.6', 'Sonnet 5' doesn't."""
    have, want = words(name), words(wanted)
    if start:  # a line of a menu: "Effort High" is not the choice "High"
        return bool(want) and (have[: len(want)] == want or have[1 : len(want) + 1] == want and have[0] in {"claude", "chatgpt", "gemini", "gpt"})
    return bool(want) and any(have[i : i + len(want)] == want for i in range(min(4, max(1, len(have) - len(want) + 1))))


def known(host: str = "") -> dict[str, list[str]]:
    """Model names to choose from: the ones seen in each site's own menu."""
    seen = read_json(data_dir() / "models.json", {})
    out = {site: list(dict.fromkeys([*seen.get(site, []), *KNOWN.get(site, [])])) for site in {*seen, *KNOWN}}
    return {host: out.get(host, [])} if host else out


def _remember(host: str, names: list[str]) -> None:
    found = []
    for name in names:
        m = re.match(r"^(.{2,30}?\d+(?:\.\d+)*)(?=\s|$)", re.sub(r"\s+", " ", name.strip()))
        if m and _NAME.search(m[1]):
            found.append(m[1])
    if found and host:
        seen = read_json(data_dir() / "models.json", {})
        seen[host] = list(dict.fromkeys([*found, *seen.get(host, [])]))[:20]
        write_json(data_dir() / "models.json", seen)


def _click(ctx, c: dict) -> None:
    agent.Hands(ctx).click_at(c["x"] + c["w"] // 2, c["y"] + c["h"] // 2)


def _new_items(ctx, win, before: set) -> list[dict]:
    """What a press brought up. Waits a moment, because menus slide open."""
    end = time.monotonic() + ctx.patience(3)
    while time.monotonic() < end:
        ctx.sleep(0.35)
        now = [c for c in ctx.desk.controls(win.hwnd)
               if c["enabled"] and c["name"].strip() and c.get("type", 50000) in ITEMS and (c["name"], c["x"], c["y"]) not in before]
        if now:
            return now
    return []


def choose(ctx, win, host: str, model: str, effort: str) -> str:
    """Put the chat on this model and effort. Returns '' when it is, else why not in plain words."""
    def marks() -> set:
        return {(c["name"], c["x"], c["y"]) for c in ctx.desk.controls(win.hwnd)}

    def button() -> dict | None:
        end = time.monotonic() + ctx.patience(8)
        while True:
            b = model_button(ctx.desk.controls(win.hwnd), win, ctx.desk.chat_box(win.hwnd))
            if b or time.monotonic() > end:
                return b
            ctx.sleep(0.6)

    def pick(wanted: str, through: re.Pattern) -> bool:
        """Open the menu and press the wanted line, going through one deeper menu when needed."""
        b = button()
        if b is None:
            return False
        before = marks()
        _click(ctx, b)
        items = _new_items(ctx, win, before)
        for _ in range(3):
            if through is _MORE:
                _remember(host, [c["name"] for c in items])
            hit = next((c for c in sorted(items, key=lambda c: len(c["name"])) if fits(c["name"], wanted, start=True)), None)
            if hit:
                _click(ctx, hit)
                ctx.sleep(0.7)
                return True
            deeper = next((c for c in items if through.search(c["name"].strip())), None)
            if deeper is None:
                break
            before = marks()
            _click(ctx, deeper)
            items = _new_items(ctx, win, before)
        agent.Hands(ctx).keys("escape")
        ctx.sleep(0.3)
        agent.Hands(ctx).keys("escape")
        return False

    b = button()
    if b is None:
        return "I don't see where this page shows its model."
    name = b["name"]
    if model and not fits(split(name)[0], model):
        ctx.status(f"Changing the model to {model}")
        pick(model, _MORE)
        b = button()
        if b is None or not fits(split(b["name"])[0], model):
            return f'I can\'t change the model to "{model}". It is on "{split(b["name"])[0] if b else "?"}". This account may not have it.'
        ctx.log(f"Changed the model to {model}")
    if effort and split(b["name"])[1].lower() != effort.lower():
        ctx.status(f"Changing the effort to {effort}")
        done = pick(effort, re.compile(r"^(effort|thinking|reasoning)\b", re.I))
        b = button()
        now = split(b["name"])[1] if b else ""
        if not done or (now and now.lower() != effort.lower()):
            return f'I can\'t change the effort to "{effort}".' + (f' It is on "{now}".' if now else "")
        ctx.log(f"Changed the effort to {effort}")
    return ""

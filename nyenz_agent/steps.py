"""The fixed steps of a task. No AI needed: open, ask a chat, read its answer, paste, press, copy, wait, wait for me."""

from __future__ import annotations

import re
import time
from typing import Any

from . import agent
from .desktop.base import DesktopError, StopRun, Win
from .reading import AnswerWatch, human_check, is_stop_button, limit_message, sign_in_page

KINDS = {"open", "send", "read", "paste", "press", "copy", "wait", "me", "do"}
LIMITS = {"text": 50_000, "what": 500, "window": 60, "save": 60, "message": 500, "keys": 40, "browser": 20, "profile": 80, "slot": 12}
MAX_STEPS = 200


class StepFailed(Exception):
    """Plain words for the person."""


def clean(steps: Any) -> list[dict]:
    """Only well-formed steps are ever saved or run."""
    if not isinstance(steps, list) or not steps:
        raise ValueError("A task needs at least one step.")
    if len(steps) > MAX_STEPS:
        raise ValueError(f"A task can have at most {MAX_STEPS} steps.")
    out = []
    for n, raw in enumerate(steps, 1):
        if not isinstance(raw, dict) or raw.get("kind") not in KINDS:
            raise ValueError(f"Step {n} is not something I know how to do.")
        step: dict[str, Any] = {"kind": raw["kind"]}
        for key, limit in LIMITS.items():
            if isinstance(raw.get(key), str) and raw[key].strip():
                step[key] = raw[key].strip()[:limit]
        if raw["kind"] == "wait":
            step["seconds"] = max(1, min(86_400, int(raw.get("seconds") or 5)))
        needed = {"open": "what", "send": "text", "paste": "text", "press": "keys", "do": "text", "me": "message"}.get(step["kind"])
        if needed and not step.get(needed):
            raise ValueError(f"Step {n} is not filled in yet.")
        if step["kind"] in {"send", "read"} and not step.get("window"):
            raise ValueError(f"Step {n}: choose which window.")
        if step["kind"] == "press":
            from .freefall.act.keys import parse_combo

            if parse_combo(step["keys"].replace(" ", "")) is None:
                raise ValueError(f'Step {n}: I don\'t know the key "{step["keys"]}". Example: ctrl+t')
        out.append(step)
    return out


def fill(text: str, saved: dict[str, str]) -> str:
    """Put saved answers in place of {{name}}."""
    def swap(match: re.Match) -> str:
        name = match[1].strip()
        if name not in saved:
            raise StepFailed(f'There is nothing saved as "{name}" yet.')
        return saved[name]

    return re.sub(r"\{\{([^{}]{1,60})\}\}", swap, text)


def chat_steps(plan: dict) -> list[dict]:
    """Turn the Chats page into steps.

    mode 'same': one question to every chat. 'each': a question per chat. 'pass': the answers travel: chat 1 answers,
    chat 2 gets that answer, and so on, for as many rounds as asked.
    """
    chats = plan.get("chats") or []
    mode, question = plan.get("mode"), str(plan.get("question") or "").strip()
    if not 1 <= len(chats) <= 6:
        raise ValueError("Choose between 1 and 6 chats.")
    if mode == "pass" and len(chats) < 2:
        raise ValueError("Passing answers along needs at least 2 chats.")
    names: list[str] = []
    steps: list[dict] = []
    for n, chat in enumerate(chats, 1):
        name = str(chat.get("name") or "").strip() or f"Chat {n}"
        while name in names:
            name += f" {n}"
        names.append(name)
        url = str(chat.get("url") or "").strip()
        if not url:
            raise ValueError(f"{name}: fill in its web address.")
        steps.append({"kind": "open", "what": url if "://" in url else "https://" + url, "window": name, "slot": f"grid:{n}/{len(chats)}",
                      "browser": str(chat.get("browser") or ""), "profile": str(chat.get("profile") or "")})
    if mode == "each":
        for name, chat in zip(names, chats, strict=True):
            own = str(chat.get("question") or "").strip()
            if not own:
                raise ValueError(f"{name}: write its question.")
            steps.append({"kind": "send", "window": name, "text": own})
        steps += [{"kind": "read", "window": name, "save": name} for name in names]
        return clean(steps)
    if not question:
        raise ValueError("Write the question first.")
    if mode == "same":
        steps += [{"kind": "send", "window": name, "text": question} for name in names]
        steps += [{"kind": "read", "window": name, "save": name} for name in names]
        return clean(steps)
    if mode != "pass":
        raise ValueError("Choose what the chats should do.")
    note = str(plan.get("note") or "").strip()
    rounds = max(1, min(10, int(plan.get("rounds") or 1)))
    last = ""
    for r in range(1, rounds + 1):
        for name in names:
            label = name if rounds == 1 else f"{name}, round {r}"
            text = question if not last else (f"{note}\n\n" if note else "") + "{{" + last + "}}"
            steps += [{"kind": "send", "window": name, "text": text}, {"kind": "read", "window": name, "save": label}]
            last = label
    return clean(steps)


def describe(step: dict) -> str:
    k = step["kind"]
    short = lambda t: re.sub(r"\s+", " ", t)[:70]  # noqa: E731
    return {
        "open": f"Open {short(step.get('what', ''))}", "send": f"Ask {step.get('window')}: {short(step.get('text', ''))}",
        "read": f"Wait for {step.get('window')}'s answer", "paste": f"Paste: {short(step.get('text', ''))}", "press": f"Press {step.get('keys')}",
        "copy": f"Copy and save as {step.get('save', 'Copied')}", "wait": f"Wait {step.get('seconds')} seconds", "me": f"Wait for you: {short(step.get('message', ''))}",
        "do": short(step.get("text", "")),
    }[k]


# -------------------------------------------------------------------- windows a task opened
def need_window(ctx, label: str) -> Win:
    """The task's window with this name; opened again when it was closed or the laptop restarted."""
    if not label:
        win = agent.front_window(ctx)
        if win is None:
            raise StepFailed("No window is open to work in. Add an Open step first.")
        return win
    hwnd = ctx.windows.get(label)
    win = ctx.desk.window(hwnd) if hwnd else None
    if win:
        return win
    for step in ctx.run["steps"]:
        if step["kind"] == "open" and step.get("window") == label:
            ctx.log(f"Opening {label} again")
            return do_open(ctx, step)
    raise StepFailed(f'No step opens a window called "{label}".')


def bring(ctx, win: Win) -> Win:
    ctx.hold_for_person()
    if not ctx.desk.focus(win.hwnd):
        raise StepFailed(f'I could not bring "{win.title}" to the front.')
    return ctx.desk.window(win.hwnd) or win


def do_open(ctx, step: dict) -> Win:
    ctx.hold_for_person()
    win = ctx.desk.open(fill(step["what"], ctx.saved), step.get("browser") or ctx.settings["browser"], step.get("profile", ""))
    if step.get("slot") and step["slot"] != "as_is":
        ctx.desk.place(win.hwnd, step["slot"])
    if step.get("window"):
        ctx.windows[step["window"]] = win.hwnd
    return win


# -------------------------------------------------------------------- talking to a chat page
def chat_box_or_person(ctx, win: Win):
    """The message box. When there is none yet (still loading, signed out), wait a little, then call the person."""
    end = time.monotonic() + ctx.patience(20)
    while time.monotonic() < end:
        ctx.check()
        agent.look_for_person(ctx, ctx.desk.window(win.hwnd))
        box = ctx.desk.chat_box(win.hwnd)
        if box:
            return box
        ctx.sleep(0.7)
    signed_out = sign_in_page(ctx.desk.page_text(win.hwnd))
    message = ("Sign in on this page yourself. I carry on when the message box shows." if signed_out
               else "I can't find the message box. Click it with your mouse, then press Continue here.")
    ctx.desk.focus(win.hwnd)
    ctx.need_person("sign_in" if signed_out else "click", message, solved=(lambda: ctx.desk.chat_box(win.hwnd) is not None) if signed_out else None)
    return ctx.desk.chat_box(win.hwnd)


def _squash(text: str) -> str:
    return re.sub(r"\W+", "", text).lower()


def do_send(ctx, step: dict) -> None:
    label, question = step["window"], fill(step["text"], ctx.saved)
    win = need_window(ctx, label)
    hands = agent.Hands(ctx)
    mark = _squash(question)[:60]
    empty_at_first = True

    def landed() -> bool:
        """Our text, and nothing else in front of it, is in the message box (or attached to the page, as some sites do with long text)."""
        box = ctx.desk.chat_box(win.hwnd)
        inside = _squash(box.value) if box else ""
        if not mark or inside.startswith(mark):
            return True
        return not inside and mark in _squash(ctx.desk.page_text(win.hwnd))[-6000 - len(question):] and mark not in _squash(before)

    for attempt in (1, 2, 3):
        win = bring(ctx, win)
        box = chat_box_or_person(ctx, win)
        win = bring(ctx, win)
        if attempt == 1:
            before = ctx.desk.page_text(win.hwnd)
            empty_at_first = not (box and _squash(box.value))
        if box:
            hands.click_at(*box.centre)
        spot = ctx.desk.focused()
        if spot and spot.get("password"):
            raise StepFailed("The cursor is in a password box, so I stopped.")
        if attempt > 1 and empty_at_first and box and _squash(box.value):
            hands.keys("ctrl+a")  # clear a half paste of ours; a draft of the person is never cleared
        if hands.paste(question, landed):
            break
        if attempt == 3 or not empty_at_first:
            ctx.need_person("click", f"The message box of {label} doesn't hold the right text. Clear the box, paste with Ctrl+V, then press Continue "
                            "here. Don't send it.", copy=question)
            win = bring(ctx, win)
            if ctx.desk.chat_box(win.hwnd) and not landed():
                raise StepFailed(f"The right text is not in {label}'s message box, so I did not send anything.")
            break
    ctx.run["sent"] = {**ctx.run.get("sent", {}), label: {"before": before[-200_000:], "question": question}}
    ctx.commit()
    hands.keys("return")
    if not _left_the_box(ctx, win, question):
        button = next((b for b in ctx.desk.controls(win.hwnd) if re.match(r"^(send|submit)\b", b["name"], re.I) and b["enabled"]), None)
        if button:
            hands.click_at(button["x"] + button["w"] // 2, button["y"] + button["h"] // 2)
        else:
            hands.keys("ctrl+return")
        if not _left_the_box(ctx, win, question):
            ctx.need_person("click", f"I couldn't press Send in {label}. Press it yourself, then press Continue here.")


def _left_the_box(ctx, win: Win, question: str) -> bool:
    mark = _squash(question)[:40]
    end = time.monotonic() + ctx.patience(5)
    while time.monotonic() < end:
        ctx.sleep(0.4)
        box = ctx.desk.chat_box(win.hwnd)
        if box is None or not mark or mark not in _squash(box.value):
            return True
    return False


def do_read(ctx, step: dict) -> None:
    label = step["window"]
    info = ctx.run.get("sent", {}).get(label)
    if not info:
        raise StepFailed(f"Nothing was sent to {label} yet, so there is no answer to wait for.")
    win = need_window(ctx, label)
    watch = AnswerWatch(info["before"], info["question"], quiet=ctx.patience(4))
    end = time.monotonic() + ctx.patience(420)
    while True:
        ctx.check()
        now = ctx.desk.window(win.hwnd)
        if now is None:
            raise StepFailed(f"{label}'s window was closed.")
        page, names = ctx.desk.page_text(win.hwnd), ctx.desk.names(win.hwnd)
        if human_check(now.title, page, names):
            agent.look_for_person(ctx, now)
            end = time.monotonic() + ctx.patience(420)
            continue
        if watch.feed(page, any(is_stop_button(n) for n in names), time.monotonic()):
            limit = limit_message(watch.answer)
            if limit:
                raise StepFailed(f'{label} says: "{limit}" This is the website\'s own limit for your account. Try again later.')
            ctx.save_text(step.get("save") or label, watch.answer)
            return
        if time.monotonic() > end:
            got = watch.answer
            ctx.need_person("click", f"{label} is taking very long. When its answer is complete, press Continue and I take what is there.")
            text = AnswerWatch(info["before"], info["question"])
            text.feed(ctx.desk.page_text(win.hwnd), False, 0)
            if not (text.answer or got):
                raise StepFailed(f"No answer came from {label}.")
            ctx.save_text(step.get("save") or label, text.answer or got)
            return
        ctx.sleep(1.0)


# -------------------------------------------------------------------- all steps
def do(ctx, step: dict) -> None:
    kind = step["kind"]
    try:
        if kind == "open":
            win = do_open(ctx, step)
            ctx.sleep(1.0)
            agent.look_for_person(ctx, ctx.desk.window(win.hwnd))
        elif kind == "send":
            do_send(ctx, step)
        elif kind == "read":
            do_read(ctx, step)
        elif kind in {"paste", "press", "copy"}:
            hands = agent.Hands(ctx)
            win = bring(ctx, need_window(ctx, step.get("window", "")))
            agent.look_for_person(ctx, win)
            spot = ctx.desk.focused()
            if kind == "paste":
                if spot and spot.get("password"):
                    raise StepFailed("The cursor is in a password box, so I stopped.")
                text = fill(step["text"], ctx.saved)
                if hands.gate.text_rules(text) and hands.gate.text_rules(text).action == "deny":
                    raise StepFailed("I won't paste that: it is a command that could harm this computer.")
                hands.paste(text)
            elif kind == "press":
                hands.keys(step["keys"].replace(" ", ""))
            else:
                old = ctx.desk.get_clipboard()
                ctx.desk.set_clipboard("")
                if step.get("what") == "all":
                    hands.keys("ctrl+a")
                hands.keys("ctrl+c")
                ctx.sleep(0.4)
                got = ctx.desk.get_clipboard() or ""
                if old is not None:
                    ctx.desk.set_clipboard(old)
                if not got.strip():
                    raise StepFailed("There was nothing selected to copy.")
                ctx.save_text(step.get("save") or "Copied", got.replace("\r\n", "\n"))
        elif kind == "wait":
            end = time.monotonic() + step["seconds"]
            while (left := end - time.monotonic()) > 0:
                ctx.status(f"Waiting, {int(left) + 1} seconds left")
                ctx.sleep(min(1.0, left))
        elif kind == "me":
            ctx.need_person("me", step["message"])
        elif kind == "do":
            ctx.save_text("Result", agent.run(ctx, fill(step["text"], ctx.saved)), show=False)
            ctx.run["ai_history"] = []
    except DesktopError as exc:
        raise StepFailed(str(exc)) from exc


__all__ = ["StepFailed", "StopRun", "chat_steps", "clean", "describe", "do"]

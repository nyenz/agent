"""The fixed steps of a task. No AI needed: open, ask a chat, read its answer, paste, press, copy, wait, wait for me."""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import accounts, agent, care, models
from .desktop.base import DesktopError, StopRun, Win
from .paths import user_folder
from .reading import (
    AnswerWatch,
    broke,
    code_only,
    human_check,
    is_continue_button,
    is_copy_button,
    is_retry_button,
    is_stop_button,
    limit_message,
    new_limit,
    same_answer,
    sign_in_page,
    squash,
)
from .store import data_dir, read_json, write_json

KINDS = {"open", "send", "read", "paste", "press", "copy", "wait", "me", "do", "button", "popups", "type", "signin", "signout", "attach", "tofile",
         "download", "model"}
LIMITS = {"text": 50_000, "what": 3000, "window": 60, "save": 60, "message": 500, "keys": 40, "browser": 20, "profile": 80, "slot": 14, "note": 400,
          "account": 80, "model": 60, "effort": 20}
FLAGS = ("enter", "optional", "ask")  # press Enter after; go on when the button isn't there; ask before doing it
WORDS = {"who": {"me", "skip"}, "take": {"code", "panel"}, "pick": {"last"}}
MAX_STEPS = 200


class StepFailed(Exception):
    """Plain words for the person."""


class LimitReached(StepFailed):
    """The site's own limit for this account."""

    def __init__(self, message: str, said: str, window: str) -> None:
        super().__init__(message)
        self.said, self.window = said, window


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
        step.update({k: True for k in FLAGS if raw.get(k) is True})
        step.update({k: raw[k] for k, allowed in WORDS.items() if raw.get(k) in allowed})
        if isinstance(raw.get("nth"), int) and 1 <= raw["nth"] <= 200:
            step["nth"] = raw["nth"]
        spot = clean_spot(raw.get("spot")) if raw["kind"] == "button" else None
        if spot:
            step["spot"] = spot
        if raw["kind"] == "wait":
            step["seconds"] = max(1, min(86_400, int(raw.get("seconds") or 5)))
        needed = {"open": "what", "send": "text", "paste": "text", "press": "keys", "do": "text", "me": "message", "button": "what", "type": "text", "signin": "account", "signout": "account", "attach": "what", "tofile": "text", "download": "what"}.get(step["kind"])  # noqa: E501
        if step["kind"] == "open" and not step.get("what") and step.get("browser"):
            step["what"] = "browser:"  # only the browser, with the chosen profile
        if needed and not step.get(needed) and not spot:
            raise ValueError(f"Step {n} is not filled in yet.")
        if step["kind"] in {"send", "read", "model"} and not step.get("window"):
            raise ValueError(f"Step {n}: choose which window.")
        if step["kind"] == "model" and not step.get("model") and not step.get("effort"):
            raise ValueError(f"Step {n}: write the model or choose the effort.")
        if isinstance(raw.get("after"), (int, float)):
            step["after"] = raw["after"]  # not before this moment: a used-up account is ready again then
        if step["kind"] == "press":
            from .freefall.act.keys import parse_combo

            if parse_combo(step["keys"].replace(" ", "")) is None:
                raise ValueError(f'Step {n}: I don\'t know the key "{step["keys"]}". Example: ctrl+t')
        out.append(step)
    return out


def clean_spot(raw: Any) -> dict | None:
    """Where a button without a name is and what it looks like."""
    if not isinstance(raw, dict) or not isinstance(raw.get("pic"), str) or not 0 < len(raw["pic"]) < 40_000:
        return None
    try:
        return {k: int(raw[k]) for k in ("x", "y", "w", "h", "px", "py")} | {"pic": raw["pic"]}
    except (KeyError, TypeError, ValueError):
        return None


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
    if not 1 <= len(chats) <= 9:
        raise ValueError("Choose between 1 and 9 chats.")
    if mode == "pass" and len(chats) < 2:
        raise ValueError("Passing answers along needs at least 2 chats.")
    names: list[str] = []
    steps: list[dict] = []
    for n, chat in enumerate(chats, 1):
        name = str(chat.get("name") or "").strip() or f"Chat {n}"
        while name in names:
            name += f" {n}"
        names.append(name)
        if chat.get("account"):
            steps.append({"kind": "signin", "account": str(chat["account"]), "window": name, "slot": f"grid:{n}/{len(chats)}"})
            continue
        url = str(chat.get("url") or "").strip()
        if not url:
            raise ValueError(f"{name}: fill in its web address.")
        steps.append({"kind": "open", "what": url if "://" in url else "https://" + url, "window": name, "slot": f"grid:{n}/{len(chats)}",
                      "browser": str(chat.get("browser") or ""), "profile": str(chat.get("profile") or "")})
    for name, chat in zip(names, chats, strict=True):
        choice = {k: str(chat.get(k) or "").strip() for k in ("model", "effort")}
        if any(choice.values()):
            steps.append({"kind": "model", "window": name, **choice})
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
        "open": "Open the browser" if step.get("what") == "browser:"
        else f"Open {short(step.get('what', ''))}", "send": f"Ask {step.get('window')}: {short(step.get('text', ''))}",
        "read": f"Wait for {step.get('window')}'s answer", "paste": f"Paste: {short(step.get('text', ''))}", "press": f"Press {step.get('keys')}",
        "copy": f"Copy and save as {step.get('save', 'Copied')}", "wait": f"Wait {step.get('seconds')} seconds", "me": f"Wait for you: {short(step.get('message', ''))}",
        "do": short(step.get("text", "")), "button": f"Press the button {short(step.get('what') or 'I know by its look')}",
        "model": f"Use {' '.join(filter(None, (step.get('model'), step.get('effort'))))} in {step.get('window')}", "popups": "Close pop-ups",
        "attach": f"Attach {short(step.get('what', ''))}", "tofile": f"Save as a file: {step.get('what') or 'Answer'}",
        "download": f"Download with {short(step.get('what', ''))}",
        "signin": f"Sign in: {step.get('window') or 'the account'}", "signout": f"Sign out: {step.get('window') or 'the account'}",
        "type": f"Type {short(step.get('text', ''))}" + (f" in {short(step['what'])}" if step.get("what") else ""),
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
        if step["kind"] in {"open", "signin"} and step.get("window") == label:
            ctx.log(f"Opening {label} again")
            return do_open(ctx, step)
    raise StepFailed(f'No step opens a window called "{label}".')


def bring(ctx, win: Win) -> Win:
    ctx.hold_for_person()
    if not ctx.desk.focus(win.hwnd):
        raise StepFailed(f'I could not bring "{win.title}" to the front.')
    ctx.desk.fit(win.hwnd)
    return ctx.desk.window(win.hwnd) or win


def the_account(ctx, step: dict) -> dict:
    a = ctx.accounts.get(step.get("account", ""))
    if a is None:
        raise StepFailed("That account is no longer on the Accounts page.")
    return a


def do_signin(ctx, step: dict) -> None:
    """Open the account's page in its own browser profile and make sure the right account is in."""
    a = the_account(ctx, step)
    wait = (a.get("ready_at") or 0) - time.time()
    if wait > 0:
        ctx.log(f"{a['name']} is used up until about {time.strftime('%H:%M', time.localtime(a['ready_at']))}. I try anyway", "warn")
    win = do_open(ctx, step)
    ctx.sleep(1.5)
    if ctx.background:  # changing accounts goes through Google's own window, so here the account must be in already
        if ctx.accounts.sharing(a):
            raise StepFailed(f"{a['name']} shares its browser profile with another account. Changing accounts needs the screen.")
        if not ctx.desk.chat_box(win.hwnd) and sign_in_page(ctx.desk.page_text(win.hwnd)):
            ctx.need_person("sign_in", f"Sign in as {a.get('email') or a['name']} on this page. I carry on when the message box shows.",
                            solved=lambda: ctx.desk.chat_box(win.hwnd) is not None)
        return
    accounts.sign_in(ctx, win, a, ctx.accounts.sharing(a))


def do_signout(ctx, step: dict) -> None:
    a = the_account(ctx, step)
    label = step.get("window", "")
    win = need_window(ctx, label) if label else None
    if win is None:
        ctx.hold_for_person()
        win = ctx.desk.open(accounts.address(a), a.get("browser") or ctx.settings["browser"], a.get("profile", ""))
        ctx.sleep(2)
    accounts.sign_out(ctx, win, a)


def do_open(ctx, step: dict) -> Win:
    ctx.hold_for_person()
    if step["kind"] == "signin":
        a = the_account(ctx, step)
        win = ctx.desk.open(accounts.address(a), a.get("browser") or ctx.settings["browser"], a.get("profile", ""))
    else:
        win = ctx.desk.open(fill(step["what"], ctx.saved), step.get("browser") or ctx.settings["browser"], step.get("profile", ""))
    slot = step.get("slot", "as_is")
    if slot.startswith("auto"):  # all windows with this choice share the screen (or that half) evenly
        group = [s for s in ctx.run["steps"] if s["kind"] in {"open", "signin"} and s.get("slot") == slot]
        half = {"auto-left": "@left", "auto-right": "@right"}.get(slot, "")
        slot = f"grid:{next(n for n, s in enumerate(group, 1) if s is step or s == step)}/{len(group)}{half}"
    if slot != "as_is":
        ctx.desk.place(win.hwnd, slot)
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
        care.clear_popups(ctx, ctx.desk.window(win.hwnd))
        ctx.sleep(0.7)
    signed_out = sign_in_page(ctx.desk.page_text(win.hwnd))
    message = ("Sign in on this page yourself. I carry on when the message box shows." if signed_out
               else "I can't find the message box. Click it with your mouse, then press Continue here.")
    ctx.desk.focus(win.hwnd)
    ctx.need_person("sign_in" if signed_out else "click", message, solved=(lambda: ctx.desk.chat_box(win.hwnd) is not None) if signed_out else None)
    return ctx.desk.chat_box(win.hwnd)


_squash = squash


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
    ctx.run["sent"] = {**ctx.run.get("sent", {}), label: {"before": before[-200_000:], "question": question, "at": time.time()}}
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


# -------------------------------------------------------------------- waiting for an answer and taking it
def _site(ctx, label: str) -> str:
    step = next((s for s in ctx.run["steps"] if s["kind"] in {"open", "signin"} and s.get("window") == label), {})
    a = ctx.accounts.get(step["account"]) if step.get("account") else None
    return urlsplit(accounts.address(a) if a else step.get("what", "")).netloc or label


def usual_time(site: str) -> float:
    """Seconds this site usually takes, learned from its earlier answers. 0: not known yet."""
    value = read_json(data_dir() / "chat_times.json", {}).get(site, 0)
    return float(value) if isinstance(value, (int, float)) else 0.0


def _learn_time(site: str, seconds: float) -> None:
    times = read_json(data_dir() / "chat_times.json", {})
    old = times.get(site)
    times[site] = round(seconds if not isinstance(old, (int, float)) else 0.7 * old + 0.3 * seconds, 1)
    write_json(data_dir() / "chat_times.json", times)


def _press(ctx, win: Win, test) -> bool:
    """Click the lowest control of the page whose name passes `test`."""
    hits = [c for c in ctx.desk.controls(win.hwnd) if c["enabled"] and test(c["name"])]
    if not hits:
        return False
    b = max(hits, key=lambda c: c["y"])
    bring(ctx, win)
    agent.Hands(ctx).click_at(b["x"] + b["w"] // 2, b["y"] + b["h"] // 2)
    return True


def copy_answer(ctx, win: Win, answer: str, question: str = "") -> str:
    """The answer as the site's own Copy button gives it, with tables and code intact. '' when no button gives this answer."""
    buttons = sorted((c for c in ctx.desk.controls(win.hwnd) if c["enabled"] and is_copy_button(c["name"])), key=lambda c: -c["y"])[:4]
    if not buttons:
        return ""
    old = ctx.desk.get_clipboard()
    try:
        for b in buttons:  # from the bottom up; a code block or your own question can have a Copy button too
            bring(ctx, win)
            ctx.desk.set_clipboard("")
            agent.Hands(ctx).click_at(b["x"] + b["w"] // 2, b["y"] + b["h"] // 2)
            for _ in range(8):
                ctx.sleep(0.25)
                got = (ctx.desk.get_clipboard() or "").replace("\r\n", "\n").strip()
                if got:
                    break
            if same_answer(got, answer) and squash(got) != squash(question):
                ctx.log(f'Copied with the page\'s own "{b["name"].strip()}" button')
                return got
        return ""
    finally:
        ctx.desk.set_clipboard(old or "")


def copy_panel(ctx, win: Win, answer: str) -> str:
    """What the side panel holds (Claude's artifacts, ChatGPT's canvas): the topmost Copy button in the right half that doesn't give the answer itself."""
    middle = win.x + win.w * 0.5
    buttons = sorted((c for c in ctx.desk.controls(win.hwnd) if c["enabled"] and is_copy_button(c["name"]) and c["x"] + c["w"] / 2 > middle), key=lambda c: c["y"])[:4]
    old = ctx.desk.get_clipboard()
    try:
        for b in buttons:
            bring(ctx, win)
            ctx.desk.set_clipboard("")
            agent.Hands(ctx).click_at(b["x"] + b["w"] // 2, b["y"] + b["h"] // 2)
            for _ in range(8):
                ctx.sleep(0.25)
                got = (ctx.desk.get_clipboard() or "").replace("\r\n", "\n").strip()
                if got:
                    break
            if got and not same_answer(got, answer):
                ctx.log("Copied from the side panel")
                return got
        return ""
    finally:
        ctx.desk.set_clipboard(old or "")


def take(ctx, step: dict, win: Win, answer: str) -> None:
    """Save the finished answer: the way the Copy button gives it, else the text read from the page."""
    if not answer.strip():
        raise StepFailed(f"No answer came from {step['window']}.")
    if step.get("take") == "panel":
        text = copy_panel(ctx, win, answer)
        if not text:
            raise StepFailed("I see no side panel with a Copy button. Open the panel on the page, then press Try again.")
        ctx.save_text(step.get("save") or step["window"], text)
        return
    text = copy_answer(ctx, win, answer, ctx.run.get("sent", {}).get(step["window"], {}).get("question", "")) or answer
    if step.get("take") == "code":
        code = code_only(text)
        if code:
            text = code
        else:
            ctx.log("I found no code block in this answer, so I took all of it", "warn")
    ctx.save_text(step.get("save") or step["window"], text)


def do_read(ctx, step: dict) -> None:
    label = step["window"]
    info = ctx.run.get("sent", {}).get(label)
    if not info:
        raise StepFailed(f"Nothing was sent to {label} yet, so there is no answer to wait for.")
    win = need_window(ctx, label)
    site, sent_at = _site(ctx, label), info.get("at") or time.time()
    usual, retried, more = usual_time(site), False, 0
    watch = AnswerWatch(info["before"], info["question"], quiet=ctx.patience(4))
    clock = {"end": time.monotonic() + ctx.patience(420), "look": time.monotonic() + ctx.patience(12), "seen": time.monotonic()}

    def poll() -> tuple[str, str]:
        """Only looks, so another task may use the screen. Comes back when something has to be done: (what, details)."""
        while True:
            ctx.check()
            now = ctx.desk.window(win.hwnd)
            if now is None:
                return "closed", ""
            page, names = ctx.desk.page_text(win.hwnd), ctx.desk.names(win.hwnd)
            if human_check(now.title, page, names):
                return "human", ""
            busy, before = any(is_stop_button(n) for n in names), watch.answer
            if watch.feed(page, busy, time.monotonic()):
                limit = limit_message(watch.answer) or (new_limit(info["before"], page) if len(watch.answer) < 300 else "")
                return ("limit", limit) if limit else ("done", "more" if any(is_continue_button(n) for n in names) else "")
            if watch.answer != before:
                clock["seen"] = time.monotonic()
            if not busy and not watch.answer and (limit := new_limit(info["before"], page)):
                return "limit", limit
            if time.monotonic() > clock["end"]:
                return "late", ""
            if not busy and not watch.answer and time.monotonic() > clock["look"]:
                clock["look"] = time.monotonic() + ctx.patience(12)
                return "look", ""
            if time.monotonic() - clock["seen"] > ctx.patience(40) and ctx.runner.turns != turn:
                clock["seen"] = time.monotonic()
                return "covered", ""  # hidden behind another task's window, a page can fall asleep
            left = 5 * round((usual - (time.time() - sent_at)) / 5)
            when = f", usually ready in about {left} seconds" if left > 0 else ", longer than usual" if usual and left < -usual else ""
            ctx.status(f"{label} is {'writing' if watch.answer else 'thinking'}{when}")
            ctx.sleep(1.0)

    while True:
        turn = ctx.runner.turns
        with ctx.away():
            what, details = poll()
        ctx.check()
        now = ctx.desk.window(win.hwnd)
        if what == "closed" or now is None:
            raise StepFailed(f"{label}'s window was closed.")
        if what == "human":
            agent.look_for_person(ctx, now)
            clock["end"] = time.monotonic() + ctx.patience(420)
        elif what == "limit":
            raise LimitReached(f'{label} says: "{details}" This is the website\'s own limit for your account.', details, label)
        elif what == "look":
            care.clear_popups(ctx, now, step.get("note", ""))
        elif what == "covered":
            bring(ctx, win)
            ctx.sleep(1.5)
        elif what == "late":
            ctx.need_person("click", f"{label} is taking very long. When its answer is complete, press Continue and I take what is there.")
            text = AnswerWatch(info["before"], info["question"])
            text.feed(ctx.desk.page_text(win.hwnd), False, 0)
            take(ctx, step, win, text.answer or watch.answer)
            return
        else:
            if ctx.runner.turns != turn:  # another task was in front meanwhile: look again before believing it is finished
                bring(ctx, win)
                ctx.sleep(1.5)
                had, busy = watch.answer, any(is_stop_button(n) for n in ctx.desk.names(win.hwnd))
                watch.feed(ctx.desk.page_text(win.hwnd), busy, time.monotonic())
                if busy or watch.answer != had:
                    continue
            if details == "more" and more < 5 and _press(ctx, win, is_continue_button):
                more += 1
                ctx.log(f"{label} stopped halfway. I pressed Continue")
                ctx.sleep(2)
                continue
            if broke(watch.answer):
                if not retried and _press(ctx, win, is_retry_button):
                    retried = True
                    ctx.log(f"{label} had an error. I pressed Retry", "warn")
                    ctx.sleep(3)
                    continue
                raise StepFailed(f'{label} says: "{watch.answer.splitlines()[0][:160]}"')
            _learn_time(site, time.time() - sent_at)
            take(ctx, step, win, watch.answer)
            return


# -------------------------------------------------------------------- a button by its name
def pressable(controls: list[dict]) -> list[dict]:
    """Everything with a name that can be pressed: not typing boxes, plain text or whole pages."""
    return [c for c in controls if c["enabled"] and c["name"].strip() and c.get("type", 50000) not in (50004, 50020, 50030)]


def find_button(controls: list[dict], name: str, last: bool = False, nth: int = 0) -> dict | None:
    """The control with this name: exactly, else one that starts with it, else one that holds it."""
    wanted = name.strip().lower()
    live = pressable(controls)
    for test in (lambda n: n == wanted, lambda n: n.startswith(wanted), lambda n: wanted in n):
        hits = [c for c in live if test(c["name"].strip().lower())]
        if hits:
            if last:
                return max(hits, key=lambda c: c["y"])
            if nth and len(hits) >= nth:  # several with this name: the same one as before, counted from the top
                return sorted(hits, key=lambda c: (c["y"], c["x"]))[nth - 1]
            return min(hits, key=lambda c: len(c["name"]))
    return None


def find_box(controls: list[dict], name: str) -> dict | None:
    """A typing box by its name."""
    wanted = name.strip().lower()
    boxes = [c for c in controls if c["enabled"] and c.get("type") in (50003, 50004, 50030)]
    for test in (lambda n: n == wanted, lambda n: n.startswith(wanted), lambda n: wanted in n):
        hit = next((c for c in boxes if test(c["name"].strip().lower())), None)
        if hit:
            return hit
    return None


def do_type(ctx, step: dict, win: Win) -> None:
    """Put text in a box by its name (or where the cursor is). What was in a box is replaced; a document is added to."""
    hands, text = agent.Hands(ctx), fill(step["text"], ctx.saved)
    denied = hands.gate.text_rules(text)
    if denied and denied.action == "deny":
        raise StepFailed("I won't type that: it is a command that could harm this computer.")
    win = bring(ctx, win)
    if step.get("what"):
        end = time.monotonic() + ctx.patience(15)
        while not (box := find_box(ctx.desk.controls(win.hwnd), step["what"])):
            if time.monotonic() > end:
                raise StepFailed(f'I can\'t find a box called "{step["what"]}" in "{win.title[:60]}".')
            care.clear_popups(ctx, win, step.get("note", ""))
            ctx.sleep(0.7)
        if box.get("password"):
            raise StepFailed("That is a password box. Only you type there.")
        hands.click_at(box["x"] + box["w"] // 2, box["y"] + box["h"] // 2)
        if box["type"] == 50030:
            hands.keys("ctrl+end")
        elif box.get("value"):
            hands.keys("ctrl+a")
    agent.no_password(ctx)
    hands.paste(text)
    if step.get("enter"):
        ctx.commit()
        if "nothing changed" not in agent.enter(ctx, hands, win):
            return
        raise StepFailed("I typed the text and pressed Enter, but nothing changed on the screen.")


def _quietly(ctx, win: Win, b: dict) -> bool:
    """The person is using the mouse: press through Windows instead. Counts only when the window really changed."""
    before = agent.page_mark(ctx, win.hwnd)
    if not ctx.desk.press_quietly(b):
        return False
    for _ in range(4):
        ctx.sleep(0.4)
        if ctx.desk.window(win.hwnd) is None or agent.page_mark(ctx, win.hwnd) != before:
            ctx.log(f"Pressed {b['name'].strip()[:60]} without your mouse")
            return True
    return False


# -------------------------------------------------------------------- files
def results_dir() -> Path:
    folder = user_folder("Documents") / "Nyenz Automation Agent"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def do_attach(ctx, step: dict, win: Win) -> None:
    """Files go into a chat by pasting them, as after Copy in Explorer. No file window to steer, so it works on every site that takes a paste."""
    files = [Path(p.strip().strip('"')) for p in fill(step["what"], ctx.saved).splitlines() if p.strip()]
    gone = next((f for f in files if not f.is_file()), None)
    if gone or not files:
        raise StepFailed(f'I can\'t find the file "{gone}".')
    win = bring(ctx, win)
    box = chat_box_or_person(ctx, win)
    win = bring(ctx, win)
    hands = agent.Hands(ctx)
    if box:
        hands.click_at(*box.centre)
    agent.no_password(ctx)
    before = _all_words(ctx, win)
    old = ctx.desk.get_clipboard()
    ctx.desk.set_clipboard_files([str(f) for f in files])
    try:
        ctx.commit()
        hands.keys("ctrl+v")
        end = time.monotonic() + ctx.patience(40)
        while time.monotonic() < end:
            ctx.sleep(0.6)
            now = _all_words(ctx, win)
            if all(now.count(_squash(f.stem)[:18]) > before.count(_squash(f.stem)[:18]) for f in files):
                ctx.sleep(2)
                return
    finally:
        ctx.desk.set_clipboard(old or "")
    raise StepFailed(f"I pasted {files[0].name}, but I don't see it on the page. If it is there, press I did it. If not, attach it yourself.")


def _all_words(ctx, win: Win) -> str:
    return _squash(ctx.desk.page_text(win.hwnd) + " " + " ".join(ctx.desk.names(win.hwnd)))


def do_tofile(ctx, step: dict) -> None:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", step.get("what") or "Answer")
    name = " ".join(name.split()).strip(" .") or "Answer"
    stem, dot, end = name.rpartition(".")
    if not dot or not re.fullmatch(r"\w{1,8}", end):
        stem, end = name, "txt"
    if f".{end.lower()}" in {".exe", ".bat", ".cmd", ".ps1", ".vbs", ".msi", ".scr", ".com", ".lnk", ".reg", ".hta", ".wsf"}:
        raise StepFailed("For safety I don't make files that can run by themselves. Use another ending, such as .txt or .html.")
    path, n = results_dir() / f"{stem}.{end}", 2
    while path.exists():  # an older file is never written over
        path, n = results_dir() / f"{stem} ({n}).{end}", n + 1
    path.write_text(fill(step["text"], ctx.saved), encoding="utf-8")
    ctx.save_text(step.get("save") or stem, str(path), show=False)
    ctx.log(f"Saved as {path}", "good")


def downloads() -> dict[Path, int]:
    """The finished files in the Downloads folder and their sizes."""
    out = {}
    for p in user_folder("Downloads").glob("*"):
        try:
            if p.is_file() and p.suffix.lower() not in {".crdownload", ".part", ".tmp"}:
                out[p] = p.stat().st_size
        except OSError:
            continue  # renamed at this very moment
    return out


def do_download(ctx, step: dict, win: Win) -> None:
    before = set(downloads())
    do_button(ctx, step, win)
    end, sizes = time.monotonic() + ctx.patience(300), {}
    while time.monotonic() < end:
        now = {p: size for p, size in downloads().items() if p not in before}
        if now and now == sizes:
            path = max(now, key=lambda p: p.stat().st_mtime)
            ctx.save_text(step.get("save") or "Download", str(path), show=False)
            ctx.log(f"Downloaded {path.name}", "good")
            return
        sizes = now
        ctx.status("Waiting for the download")
        ctx.sleep(1)
    raise StepFailed("No new file came into your Downloads folder.")


def do_button(ctx, step: dict, win: Win) -> None:
    end = time.monotonic() + ctx.patience(4 if step.get("optional") else 15)
    while True:
        last, name, nth = step.get("pick") == "last", step.get("what", ""), step.get("nth", 0)
        b = None
        if step.get("spot"):  # it had no name: its look says more than the words near it
            win = bring(ctx, win)
            at = ctx.desk.find_picture(win.hwnd, step["spot"])
            if at:
                agent.Hands(ctx).click_at(*at)
                ctx.log("Found the button by its look")
                ctx.sleep(0.8)
                return
        elif name:
            b = find_button(ctx.desk.controls(win.hwnd), name, last, nth)
        if b:
            if ctx.settings["quiet"] and ctx.person_here() and _quietly(ctx, win, b):
                return
            win = bring(ctx, win)
            b = find_button(ctx.desk.controls(win.hwnd), name, last, nth) or b  # it can move when the window comes forward
            agent.Hands(ctx).click_at(b["x"] + b["w"] // 2, b["y"] + b["h"] // 2)
            ctx.sleep(0.8)
            return
        if time.monotonic() > end:
            break
        ctx.status(f"Looking for the button {name or 'by its look'}")
        care.clear_popups(ctx, win, step.get("note", ""))
        ctx.sleep(0.7)
    if step.get("optional"):
        ctx.log(f"{name or 'That button'} wasn't there. Going on")
        return
    if step.get("spot") and not name:
        raise StepFailed(f'I can\'t find the button that you showed me in "{win.title[:60]}". The page looks different now.')
    raise StepFailed(f'I can\'t find a button called "{name}" in "{win.title[:60]}".')


# -------------------------------------------------------------------- all steps
def do(ctx, step: dict) -> None:
    kind = step["kind"]
    try:
        if step.get("ask") and not ctx.approve(describe(step), step.get("window", "")):
            ctx.log("You said no, so I left this step out", "warn")
            return
        if kind == "open":
            win = do_open(ctx, step)
            ctx.sleep(1.0)
            agent.look_for_person(ctx, ctx.desk.window(win.hwnd))
        elif kind == "signin":
            do_signin(ctx, step)
        elif kind == "signout":
            do_signout(ctx, step)
        elif kind == "send":
            do_send(ctx, step)
        elif kind == "read":
            do_read(ctx, step)
        elif kind == "popups":
            win = bring(ctx, need_window(ctx, step.get("window", "")))
            closed = 0
            while closed < 4 and care.clear_popups(ctx, win, step.get("note", "")):
                closed += 1
            if not closed:
                ctx.log("There was no pop-up")
        elif kind == "type":
            win = need_window(ctx, step.get("window", ""))
            agent.look_for_person(ctx, win)
            care.clear_popups(ctx, win, step.get("note", ""))
            do_type(ctx, step, win)
        elif kind == "model":
            win = bring(ctx, need_window(ctx, step["window"]))
            chat_box_or_person(ctx, win)
            why = models.choose(ctx, win, _site(ctx, step["window"]), step.get("model", ""), step.get("effort", ""))
            if why:
                raise StepFailed(why + " Choose it yourself on the page and press I did it, or skip this step.")
        elif kind == "copy" and step.get("what") == "mine":
            sent = ctx.run.get("sent", {})
            mine = sent.get(step.get("window", "")) or (list(sent.values())[-1] if sent else None)
            if not mine:
                raise StepFailed("Nothing was sent in this chat yet.")
            ctx.save_text(step.get("save") or "My message", mine["question"])
        elif kind == "copy" and step.get("what") == "clipboard":
            got = (ctx.desk.get_clipboard() or "").replace("\r\n", "\n")
            if not got.strip():
                raise StepFailed("Nothing was copied yet.")
            ctx.save_text(step.get("save") or "Copied", got)
        elif kind == "attach":
            do_attach(ctx, step, need_window(ctx, step.get("window", "")))
        elif kind == "tofile":
            do_tofile(ctx, step)
        elif kind == "download":
            do_download(ctx, step, need_window(ctx, step.get("window", "")))
        elif kind == "button":
            win = need_window(ctx, step.get("window", ""))
            agent.look_for_person(ctx, win)
            do_button(ctx, step, win)
        elif kind in {"paste", "press", "copy"}:
            hands = agent.Hands(ctx)
            win = bring(ctx, need_window(ctx, step.get("window", "")))
            agent.look_for_person(ctx, win)
            care.clear_popups(ctx, win, step.get("note", ""))
            spot = ctx.desk.focused()
            if kind == "paste":
                if spot and spot.get("password"):
                    raise StepFailed("The cursor is in a password box, so I stopped.")
                text = fill(step["text"], ctx.saved)
                if hands.gate.text_rules(text) and hands.gate.text_rules(text).action == "deny":
                    raise StepFailed("I won't paste that: it is a command that could harm this computer.")
                hands.paste(text)
                if step.get("enter"):
                    ctx.commit()  # from here a second try could send twice, so only the person decides that
                    result = agent.enter(ctx, hands, win)
                    if "nothing changed" in result:
                        raise StepFailed("I pasted the text and pressed Enter, but nothing changed on the screen.")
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
            with ctx.away():
                while (left := end - time.monotonic()) > 0:
                    ctx.status(f"Waiting, {int(left) + 1} seconds left")
                    ctx.sleep(min(1.0, left))
        elif kind == "me":
            ctx.need_person("me", step["message"])
        elif kind == "do":
            ctx.save_text("Result", agent.run(ctx, fill(step["text"], ctx.saved), step.get("note", "")), show=False)
            ctx.run["ai_history"] = []
    except DesktopError as exc:
        raise StepFailed(str(exc)) from exc


def by_person(ctx, step: dict) -> None:
    """The person did this step. Keep what the next steps need from it."""
    label = step.get("window", "")
    front = agent.front_window(ctx)
    if step["kind"] in {"open", "signin"} and label and front:
        ctx.windows[label] = front.hwnd
    elif step["kind"] == "send":
        ctx.run["sent"] = {**ctx.run.get("sent", {}), label: {"before": "", "question": fill(step["text"], ctx.saved), "at": time.time()}}
    elif step["kind"] in {"read", "copy"}:
        got = (ctx.desk.get_clipboard() or "").replace("\r\n", "\n").strip()
        if not got:
            raise StepFailed("There is nothing copied yet. Select the text, press Ctrl+C, then press I did it.")
        ctx.save_text(step.get("save") or label or "Copied", got)
    elif step["kind"] == "download":
        fresh = [p for p in downloads() if time.time() - p.stat().st_mtime < 1800]
        if not fresh:
            raise StepFailed("I see no new file in your Downloads folder.")
        ctx.save_text(step.get("save") or "Download", str(max(fresh, key=lambda p: p.stat().st_mtime)), show=False)


__all__ = ["StepFailed", "StopRun", "chat_steps", "by_person", "clean", "describe", "do"]

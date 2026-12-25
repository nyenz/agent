"""The person's accounts on chat sites: signing in with the right one, signing out, and when a used-up one is ready again.

No password is ever asked for, kept or typed. What needs a password, a code or a tap on the phone is always the person's part.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import threading
import time

from . import agent, care
from .desktop.base import DesktopError, Win
from .paths import data_dir
from .reading import human_check
from .store import Folder, new_id, read_json, write_json

log = logging.getLogger(__name__)

# How each site works, in one place. When a site changes, only its card changes.
SITES = {
    "chatgpt": {"name": "ChatGPT", "url": "https://chatgpt.com/", "sign_in": "https://chatgpt.com/auth/login", "sign_out": "https://chatgpt.com/auth/logout"},
    "claude": {"name": "Claude", "url": "https://claude.ai/new", "sign_in": "https://claude.ai/login", "sign_out": "https://claude.ai/logout"},
    # A Gemini account is a Google account. Signing out would sign the whole browser profile out of Google, so it only ever switches.
    "gemini": {"name": "Gemini", "url": "https://gemini.google.com/app", "google": True},
    "other": {"name": "Another site", "url": "", "sign_in": ""},
}
PLANS = {"free", "paid"}
LIMITS = {"name": 60, "site": 20, "url": 400, "browser": 20, "profile": 80, "email": 120, "plan": 10, "note": 300}

_MENU = re.compile(r"\b(profile|account|user)\b.{0,12}\bmenu\b|^open (?:profile|account)|^(?:my )?(?:profile|account)$", re.I)
_LOG_OUT = re.compile(r"^(log ?out|sign ?out)$", re.I)
_LOG_IN = re.compile(r"^(log ?in|sign ?in)$", re.I)
_WITH_GOOGLE = re.compile(r"\b(?:continue|sign ?in|log ?in|sign ?up)\b.{0,6}\bwith google\b", re.I)
_GOOGLE = re.compile(r"google accounts", re.I)
_BACK_TO = re.compile(r"signing back in to|sign(?:ing)? in to continue to|to continue to", re.I)
_PRIVATE = re.compile(r"enter your password|2-step verification|verify (?:that )?it(?:'|\u2019)s you|check your phone|enter (?:the |a )?code|get a verification code"
                      r"|check your (?:email|inbox)|we sent (?:a|you)", re.I)


# ---------------------------------------------------------------- the list
def clean(raw: dict, old: dict | None = None) -> dict:
    item = dict(old or {})
    for key, limit in LIMITS.items():
        if key in raw:
            item[key] = str(raw[key] or "").strip()[:limit]
    if item.get("site") not in SITES:
        raise ValueError("Choose the site.")
    if not item.get("name"):
        raise ValueError("Give the account a name.")
    if item["site"] == "other" and not re.match(r"(https?://)?[\w-]+(\.[\w-]+)+", item.get("url", "")):
        raise ValueError("Fill in the web address.")
    if item.get("email") and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", item["email"]):
        raise ValueError("That is not a whole email address. Example: name@gmail.com")
    if item["site"] == "gemini" and not item.get("email"):
        raise ValueError("Gemini needs the Gmail address, because that is the account.")
    item["plan"] = item.get("plan") if item.get("plan") in PLANS else "free"
    item.setdefault("email", "")
    return item


def address(a: dict) -> str:
    if a["site"] == "other":
        return a["url"] if "://" in a["url"] else "https://" + a["url"]
    if SITES[a["site"]].get("google"):
        return f"{SITES[a['site']]['url']}?authuser={a['email']}"  # Google opens the page as this account
    return SITES[a["site"]]["url"]


def place(a: dict) -> str:
    """Accounts of one site in one browser profile share a place: only one of them is signed in there."""
    return "|".join((a["site"], a.get("url", "") if a["site"] == "other" else "", a.get("browser", ""), a.get("profile", "")))


def _active() -> dict:
    return read_json(data_dir() / "signed_in.json", {})


def remember_active(a: dict, on: bool) -> None:
    now = _active()
    now[place(a)] = a["id"] if on else ""
    write_json(data_dir() / "signed_in.json", now)


# ---------------------------------------------------------------- when a used-up account is ready again
_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_CLOCK = r"(?P<h>\d{1,2})(?:[:.](?P<m>\d{2}))?\s*(?P<ap>[ap]\.?m\.?)?"


def reset_time(text: str, now: float | None = None) -> float | None:
    """The moment a site says a limit ends: 'resets 3 PM', 'until 4:30 PM', 'It resets Monday at 9:00', 'in 2 hours 15 minutes', 'on Dec 28 at 1 PM'."""
    start = dt.datetime.fromtimestamp(time.time() if now is None else now)
    t = re.sub(r"\s+", " ", text)
    m = re.search(r"\b(?:in|after|for)(?: about)? ((?:\d+ ?(?:days?|d|hours?|hrs?|h|minutes?|mins?|m)\b(?:,? (?:and )?)?)+)", t, re.I)
    if m:
        total = sum(int(n) * {"d": 86400, "h": 3600, "m": 60}[unit[0].lower()] for n, unit in re.findall(r"(\d+) ?([a-z]+)", m[1], re.I))
        return start.timestamp() + total if 0 < total <= 40 * 86400 else None
    m = re.search(r"(?:resets?|until|after|again|available|back|reached)\b[^\d.!?]{0,40}?(?P<day>\b(?:today|tomorrow|(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?|"  # noqa: E501
                  r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? \d{1,2}|\d{1,2} (?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*)\b)?"
                  r"(?:,? (?:at|on)? ?| ?)" + _CLOCK, t, re.I)
    day_only = None
    if not m or (not m["ap"] and not m["m"]):
        day_only = re.search(r"(?:resets?|until|after|again|available|back)\b[^\d.!?]{0,30}?\b(tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b", t, re.I)
        if not day_only:
            return None
    hour = 0 if day_only else int(m["h"])
    minute = 0 if day_only else int(m["m"] or 0)
    if not day_only and m["ap"]:
        hour = hour % 12 + (12 if m["ap"].lower().startswith("p") else 0)
    if hour > 23 or minute > 59:
        return None
    named = (day_only[1] if day_only else m["day"] or "").lower()
    when = start.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if named == "tomorrow":
        when += dt.timedelta(days=1)
    elif named and named != "today":
        week = next((i for i, d in enumerate(_DAYS) if d.startswith(named[:3])), None)
        month = next((i for i, d in enumerate(_MONTHS, 1) if d in named), None)
        number = re.search(r"\d+", named)
        if month and number:
            try:
                when = when.replace(month=month, day=int(number[0]))
            except ValueError:
                return None
            if when < start - dt.timedelta(days=1):
                when = when.replace(year=when.year + 1)
        elif week is not None:
            when += dt.timedelta(days=(week - when.weekday()) % 7)
            if when <= start:
                when += dt.timedelta(days=7)
    elif when <= start:
        when += dt.timedelta(days=1)
    return when.timestamp()


class Accounts:
    """The saved accounts and their timers. A timer keeps the clock time, so it is right after the laptop was off too."""

    def __init__(self) -> None:
        self.folder = Folder("accounts")
        self.lock = threading.RLock()

    def all(self) -> list[dict]:
        active = _active()
        return [a | {"signed_in": active.get(place(a)) == a["id"]} for a in sorted(self.folder.all(), key=lambda a: a.get("created", 0))]

    def get(self, account_id: str) -> dict | None:
        try:
            return self.folder.get(account_id)
        except ValueError:
            return None

    def save(self, raw: dict) -> dict:
        with self.lock:
            return self.folder.save(clean(raw, self.get(raw.get("id") or "")))

    def sharing(self, a: dict) -> list[dict]:
        return [b for b in self.folder.all() if b["id"] != a["id"] and place(b) == place(a)]

    def used_up(self, account_id: str, said: str) -> dict | None:
        """A site said this account reached its limit. Without a time in its words, the last wait on this site is the guess."""
        with self.lock:
            a = self.get(account_id)
            if a is None:
                return None
            waits = read_json(data_dir() / "limit_waits.json", {})
            when, now = reset_time(said), time.time()
            if when:
                waits[a["site"]] = round(when - now)
                write_json(data_dir() / "limit_waits.json", waits)
            guess = waits.get(a["site"])
            a.update(ready_at=when or (now + guess if isinstance(guess, (int, float)) and guess > 0 else 0), ready_about=not when, limit_said=said[:200], limited_at=now, told=False)  # noqa: E501
            return self.folder.save(a)

    def set_timer(self, account_id: str, ready_at: float) -> dict:
        with self.lock:
            a = self.get(account_id)
            if a is None:
                raise ValueError("That account is no longer in the list.")
            a.update(ready_at=max(0, ready_at), ready_about=False, limited_at=time.time() if ready_at else 0, told=False)
            return self.folder.save(a)

    def became_ready(self) -> list[dict]:
        """Accounts whose time has come since the last look, each told once."""
        out = []
        with self.lock:
            for a in self.folder.all():
                if a.get("limited_at") and a.get("ready_at") and a["ready_at"] <= time.time() and not a.get("told"):
                    a.update(told=True)
                    out.append(self.folder.save(a))
        return out


# ---------------------------------------------------------------- doing it
def _press(ctx, win: Win, control: dict) -> None:
    agent.to_front(ctx, win)
    agent.Hands(ctx).click_at(control["x"] + control["w"] // 2, control["y"] + control["h"] // 2)
    ctx.sleep(1.2)


def _named(controls: list[dict], test) -> dict | None:
    return next((c for c in controls if c["enabled"] and c.get("type", 50000) not in (50004, 50020, 50030) and test(c["name"].strip())), None)


def go_to(ctx, win: Win, url: str) -> None:
    """Another page in the same window, through the address bar."""
    hands = agent.Hands(ctx)
    agent.to_front(ctx, win)
    hands.keys("ctrl+l")
    hands.paste(url)
    hands.keys("return")
    ctx.sleep(2.5)


def _google_window(ctx, own: Win) -> Win | None:
    """Some sites ask for the Google account in a small window of its own, others in the same one."""
    return next((w for w in ctx.desk.windows() if _GOOGLE.search(w.title) and w.exe == own.exe), None)


def signed_out(controls: list[dict], text: str) -> bool:
    return _named(controls, lambda n: bool(_LOG_IN.match(n) or _WITH_GOOGLE.search(n))) is not None or (not controls and bool(re.search(r"\blog in\b", text[:1500], re.I)))  # noqa: E501


def who(controls: list[dict], text: str = "") -> str:
    """The email address the page shows, such as in 'Google Account: David (name@gmail.com)'. '' when it shows none."""
    for c in controls:
        found = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", c["name"])
        if found:
            return found[0].lower()
    return ""


def _open_menu(ctx, win: Win, a: dict) -> bool:
    """The account menu: by its name, or the button in the lower left corner, where ChatGPT and Claude keep it."""
    controls = ctx.desk.controls(win.hwnd)
    b = _named(controls, lambda n: bool(_MENU.search(n)) or bool(a["email"] and a["email"].lower() in n.lower()))
    if b is None:
        corner = [c for c in controls if c["enabled"] and c.get("type", 50000) in (50000, 50031) and c["x"] < win.x + 0.3 * win.w and c["y"] > win.y + 0.75 * win.h]
        b = max(corner, key=lambda c: c["y"], default=None)
    if b is None:
        return False
    _press(ctx, win, b)
    return True


def sign_out(ctx, win: Win, a: dict) -> None:
    """Sign out and see that it worked: the menu first, then the site's own sign-out page, then the person."""
    card = SITES[a["site"]]
    if card.get("google"):
        ctx.log("Gemini stays signed in: signing out there would sign the whole browser profile out of Google")
        return

    def out() -> bool:
        return signed_out(ctx.desk.controls(win.hwnd), ctx.desk.page_text(win.hwnd))

    def confirm() -> None:
        for _ in range(3):  # pressing it can open 'Are you sure?', with a button of the same name
            b = _named(ctx.desk.controls(win.hwnd), lambda n: bool(_LOG_OUT.match(n)))
            if b is None:
                return
            _press(ctx, win, b)
            ctx.sleep(1.5)

    if not out():
        ctx.status(f"Signing out of {a['name']}")
        if _open_menu(ctx, win, a):
            confirm()
        end = time.monotonic() + ctx.patience(6)
        while not out() and time.monotonic() < end:
            ctx.sleep(0.7)
        if not out() and card.get("sign_out"):
            go_to(ctx, win, card["sign_out"])
            confirm()
            ctx.sleep(2)
        if not out():
            ctx.need_person("click", f"I could not sign out of {a['name']} by myself. Do it on the page. I go on by myself when it is done.", solved=out)
    remember_active(a, False)
    ctx.log(f"Signed out of {a['name']}", "good")


def sign_in(ctx, win: Win, a: dict, others: list[dict]) -> None:
    """Make sure this account is the one signed in on this window. Looks at what the page shows now and does the one next thing."""
    card, tried, google_pressed = SITES[a["site"]], set(), 0
    end = time.monotonic() + ctx.patience(150)
    ctx.status(f"Making sure {a['name']} is signed in")

    def inside() -> bool:
        return ctx.desk.window(win.hwnd) is not None and ctx.desk.chat_box(win.hwnd) is not None and not signed_out(ctx.desk.controls(win.hwnd), "")

    def person(message: str, solved=inside) -> None:
        nonlocal end
        ctx.need_person("sign_in", message, solved=solved)
        end = time.monotonic() + ctx.patience(150)

    while time.monotonic() < end:
        ctx.check()
        now = _google_window(ctx, win) or ctx.desk.window(win.hwnd)
        if now is None:
            raise DesktopError(f"The window of {a['name']} was closed.")
        controls, text = ctx.desk.controls(now.hwnd), ctx.desk.page_text(now.hwnd)
        if human_check(now.title, text, ctx.desk.names(now.hwnd)):
            agent.look_for_person(ctx, now)
            end = time.monotonic() + ctx.patience(150)
            continue
        if _GOOGLE.search(now.title):
            if _PRIVATE.search(text):
                hwnd = now.hwnd
                person(f"Google wants to be sure it is you ({a['email'] or a['name']}). Do that part yourself. I go on by myself after it.",
                       lambda hwnd=hwnd: inside() or not (ctx.desk.window(hwnd) and _PRIVATE.search(ctx.desk.page_text(hwnd))))
                continue
            choice = _named(controls, lambda n: bool(a["email"]) and a["email"].lower() in n.lower())
            if choice and "chosen" not in tried:
                ctx.log(f"Choosing {a['email']}")
                tried.add("chosen")
                _press(ctx, now, choice)
                continue
            go_on = _named(controls, lambda n: n.lower() == "continue")
            if go_on and _BACK_TO.search(text) and not re.search(r"wants (?:additional )?access|will allow|by continuing", text, re.I):
                _press(ctx, now, go_on)
                continue
            if "chosen" not in tried or go_on:
                hwnd = now.hwnd
                why = ("Google asks for your permission. Read it and choose yourself." if go_on
                       else f"I don't see {a['email']} in Google's list. Choose or add it yourself." if a["email"] else "Choose the Google account yourself.")
                person(why + " I go on by myself after it.", lambda hwnd=hwnd: inside() or ctx.desk.window(hwnd) is None or not _GOOGLE.search(ctx.desk.window(hwnd).title))  # noqa: E501
                tried.add("chosen")
                continue
            ctx.sleep(1)
            continue
        if not signed_out(controls, text) and ctx.desk.chat_box(now.hwnd):
            seen = who(controls)
            right = (seen == a["email"].lower()) if seen and a["email"] else (_active().get(place(a)) == a["id"] or not others or "chosen" in tried or "person" in tried)
            if right:
                remember_active(a, True)
                ctx.log(f"{a['name']} is signed in", "good")
                return
            if card.get("google"):
                if "switched" in tried:
                    person(f"Gemini is open as {seen}, not {a['email']}. Choose the right account at the top right.", lambda: who(ctx.desk.controls(win.hwnd)) == a["email"].lower())  # noqa: E501
                    continue
                tried.add("switched")
                go_to(ctx, now, address(a))
                continue
            ctx.log("Another account may be signed in here, so I sign out first")
            sign_out(ctx, now, next((b for b in others if _active().get(place(a)) == b["id"]), a))
            continue
        google = _named(controls, lambda n: bool(_WITH_GOOGLE.search(n)))
        if google and (a["email"] or card.get("google")) and google_pressed < 3:
            google_pressed += 1
            tried.discard("chosen")
            _press(ctx, now, google)
            ctx.sleep(1.5)
            continue
        login = _named(controls, lambda n: bool(_LOG_IN.match(n)))
        if login and "login" not in tried:
            tried.add("login")
            _press(ctx, now, login)
            continue
        if signed_out(controls, text) and card.get("sign_in") and "page" not in tried:
            tried.add("page")
            go_to(ctx, now, card["sign_in"])
            continue
        if signed_out(controls, text) or _PRIVATE.search(text):
            tried.add("person")
            person(f"Sign in to {a['name']}{' with ' + a['email'] if a['email'] else ''} yourself on this page. I go on by myself after it.")
            continue
        if care.clear_popups(ctx, now):
            continue
        ctx.sleep(1)
    tried.add("person")
    ctx.need_person("sign_in", f"I could not see whether {a['name']} is signed in. Sign in on the page, then press Continue.", solved=inside)
    remember_active(a, True)


__all__ = ["SITES", "Accounts", "address", "clean", "new_id", "place", "reset_time", "sign_in", "sign_out"]

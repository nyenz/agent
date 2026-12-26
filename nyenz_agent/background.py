"""Working in web pages behind the person's back: no mouse, no keyboard, no clipboard.

A small add-on in the person's own browser (`addon/`) does what this module asks. It is reached on this computer only, with a secret
that lies in the add-on's own folder. `BackgroundDesk` looks like the real desktop to the steps, so every step works the same way.
"""

from __future__ import annotations

import base64
import json
import logging
import mimetypes
import secrets
import shutil
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import browsers
from .desktop.base import Box, DesktopError, Look, Win, pick_chat_box
from .freefall.elements import parse_table
from .freefall.types import DisplayGeometry, Frame
from .paths import program_dir
from .store import data_dir, read_json, write_json

log = logging.getLogger(__name__)
PORTS = range(47615, 47625)
REST_AFTER = 180  # seconds without work: the add-on then only looks in every half minute
KINDS = {"open", "send", "read", "model", "button", "type", "press", "copy", "wait", "me", "tofile", "attach", "download", "popups", "paste", "signin"}
ROLES = {50000: "AXButton", 50002: "AXCheckBox", 50003: "AXComboBox", 50004: "AXTextField", 50005: "AXLink", 50007: "AXRow", 50011: "AXMenuItem",
         50013: "AXRadioButton", 50015: "AXSlider", 50019: "AXTab", 50024: "AXRow"}
HELLO = """<!doctype html><html lang="en"><meta charset="utf-8"><title>Nyenz Automation Agent</title><style>
body{margin:0;min-height:100vh;display:grid;place-content:center;background:#EBEFED;color:#10211F;font:17px/1.6 system-ui,sans-serif}
main{max-width:560px;padding:28px;border-radius:14px;background:#DAE2DF}h1{font-size:24px;margin:0 0 8px}
section{display:none}.late section{display:block}.late p.now{display:none}</style>
<main><h1>Nyenz Automation Agent</h1><p class="now">Connecting to this browser profile. This page closes by itself.</p>
<section><p><b>The add-on is not in this browser profile yet.</b></p>
<p>In the app, open Settings and look at Work in the background. It shows the steps. You do them once for each profile.</p></section></main>
<script>const n=+(sessionStorage.n||0);if(n<5)setTimeout(()=>{sessionStorage.n=n+1;location.reload()},2500);
if(n>1)document.documentElement.classList.add('late')</script></html>"""

PRESSES = {"return", "enter", "escape", "esc", "tab", "pagedown", "pageup", "home", "end", "ctrl+a", "up", "down", "left", "right", "delete", "backspace", "space",
           "alt+left", "f5"}


def why_not(steps: list[dict]) -> str:
    """The first step that needs the real screen, in plain words. '' when all of them can be done in the background."""
    for n, s in enumerate(steps, 1):
        what = s.get("what", "")
        if s["kind"] == "open" and (what == "browser:" or not browsers.is_web(what)) and "{{" not in what:
            return f'Step {n} opens "{what if what != "browser:" else "the browser without a page"}". In the background I can only use web pages.'
        if s["kind"] not in KINDS:
            return f"Step {n} needs the screen. In the background I can only use web pages."
        if s["kind"] == "button" and s.get("spot") and not s.get("what"):
            return f"Step {n} presses a button without a name, which I know by its look. That needs the screen. Write the button's name in that step."
        if s["kind"] == "press" and s["keys"].replace(" ", "").lower() not in PRESSES:
            return f"Step {n} presses {s['keys']}, which only works on the screen."
    return ""


class Bridge:
    """The app's side of the add-on. One line of work for each browser profile."""

    def __init__(self, desk) -> None:
        self.desk = desk  # the real desktop: to open the browser, and to give the person their window back
        self.port = 0
        self.lock = threading.Condition()
        self.clients: dict[str, dict] = {}  # add-on -> {'seen', 'version', 'jobs'}
        self.answers: dict[str, dict] = {}
        self.greeted: dict[str, str] = {}  # one-time word -> add-on that saw it
        self.used = 0.0
        self.running = 0
        self.server: ThreadingHTTPServer | None = None
        kept = read_json(self._file(), {})
        self.secret = kept.get("secret") or secrets.token_urlsafe(32)
        self.pairs: dict[str, str] = kept.get("pairs", {})  # 'brave/Profile 1' -> add-on
        self.version = ""
        self._ready, self._reaching = threading.Lock(), threading.Lock()

    @staticmethod
    def _file() -> Path:
        return data_dir() / "addon.json"

    @staticmethod
    def folder() -> Path:
        return data_dir() / "Browser add-on"

    def _save(self) -> None:
        write_json(self._file(), {"secret": self.secret, "pairs": self.pairs})

    # ------------------------------------------------------------ on
    def start(self) -> None:
        with self._ready:
            if self.server:
                return
            for port in (*PORTS, 0):
                try:
                    self.server = ThreadingHTTPServer(("127.0.0.1", port), self._handler())
                    break
                except OSError:
                    continue
            if self.server is None:
                raise DesktopError("I can't talk to the browser add-on. Restart the laptop and try again.")
            self.server.daemon_threads = True
            self.port = self.server.server_port
            threading.Thread(target=self.server.serve_forever, name="addon", daemon=True).start()
            self._save()
            self.write_folder()

    def write_folder(self) -> Path:
        """The add-on's files, with the word that lets it in. They stay in one place, so an update of the app never breaks the browser's link to them."""
        to, source = self.folder(), program_dir() / "nyenz_agent" / "addon"
        to.mkdir(parents=True, exist_ok=True)
        for f in source.iterdir():
            if f.is_file() and (not (to / f.name).is_file() or (to / f.name).read_bytes() != f.read_bytes()):
                shutil.copyfile(f, to / f.name)
        write_json(to / "config.json", {"port": self.port, "secret": self.secret})
        self.version = json.loads((source / "manifest.json").read_text(encoding="utf-8"))["version"]
        return to

    def close(self) -> None:
        if self.server:
            with self.lock:
                self.lock.notify_all()
            self.server.shutdown()

    def _handler(self):
        bridge = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _say(self, code: int, body: bytes, kind: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self._say(*(200, HELLO.encode(), "text/html; charset=utf-8") if self.path.startswith("/hello") else (404, b"", "text/plain"))

            def do_POST(self):
                size = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(min(size, 60_000_000))
                origin = self.headers.get("Origin") or ""
                if not secrets.compare_digest(self.headers.get("X-Nyenz") or "", bridge.secret) or origin.startswith(("http:", "https:")):
                    return self._say(403, b"{}", "application/json")
                try:
                    said = json.loads(body)
                    out = {"/next": bridge._next, "/done": bridge._done, "/hello": bridge._hello}[self.path](said)
                except (KeyError, ValueError, TypeError):
                    return self._say(400, b"{}", "application/json")
                try:
                    self._say(200, json.dumps(out).encode(), "application/json")
                except OSError:
                    pass  # the browser was closed meanwhile

            def log_message(self, *_a):
                pass

        return H

    # ------------------------------------------------------------ what the add-on asks
    def _client(self, said: dict) -> dict:
        c = self.clients.setdefault(str(said["me"]), {"jobs": [], "seen": 0.0, "version": ""})
        c["seen"], c["version"] = time.time(), str(said.get("version", ""))
        return c

    def _next(self, said: dict) -> dict:
        with self.lock:
            c = self._client(said)
            self.lock.notify_all()
            if c["version"] != self.version and not c.get("renewed"):
                c["renewed"] = True  # the app was updated: the add-on loads its new files, once
                return {"jobs": [{"id": "renew", "do": "renew"}], "rest": True}
            got = set(said.get("got") or [])
            c["jobs"] = [j for j in c.get("sent", []) if j["id"] not in got and j["id"] not in self.answers and j["until"] > time.monotonic()] + c["jobs"]
            c["turn"] = turn = c.get("turn", 0) + 1  # only the newest call gets work: an older one may belong to a browser that is gone
            self.lock.notify_all()
            end = time.monotonic() + 24
            while c["turn"] == turn and not c["jobs"] and time.monotonic() < end and self.server and not self._resting():
                self.lock.wait(2)
            if c["turn"] != turn:
                return {"jobs": [], "rest": True}
            c["seen"] = time.time()
            jobs, c["jobs"] = c["jobs"], []
            c["sent"] = jobs  # sent again when the browser never got them
            return {"jobs": jobs, "rest": not jobs and self._resting()}

    def _resting(self) -> bool:
        return self.running == 0 and time.monotonic() - self.used > REST_AFTER

    def _done(self, said: dict) -> dict:
        with self.lock:
            self._client(said)
            self.answers[str(said["id"])] = said
            self.lock.notify_all()
        return {}

    def _hello(self, said: dict) -> dict:
        with self.lock:
            self._client(said)
            self.greeted[str(said["n"])] = str(said["me"])
            self.lock.notify_all()
        return {}

    # ------------------------------------------------------------ what the app asks
    def alive(self, client: str) -> bool:
        return time.time() - self.clients.get(client, {"seen": 0})["seen"] < 40

    def ask(self, client: str, do: str, timeout: float = 40, **more):
        """Let the add-on do one thing and wait for its answer."""
        job = {"id": uuid.uuid4().hex, "do": do, "with": more, "until": time.monotonic() + timeout}
        with self.lock:
            self.used = time.monotonic()
            self.clients.setdefault(client, {"jobs": [], "seen": 0.0, "version": ""})["jobs"].append(job)
            self.lock.notify_all()
            end = time.monotonic() + timeout
            while job["id"] not in self.answers:
                left = end - time.monotonic()
                if left <= 0:
                    log.warning("No answer to %s %s", do, more.get("name", ""))
                    raise DesktopError("The browser does not answer. Is it still open?")
                self.lock.wait(min(left, 1))
            said = self.answers.pop(job["id"])
        took = time.monotonic() - (end - timeout)
        if took > 3:
            log.warning("%s %s took %.1f s", do, more.get("name", ""), took)
        if not said.get("ok"):
            raise DesktopError(f"The browser could not do that: {said.get('error', '')}")
        return said.get("value")

    def reach(self, browser: str, profile: str, patience: float = 35) -> str:
        """The add-on in this browser profile. Opens the browser when it is closed."""
        with self._reaching:  # two tasks at once: the second finds it there
            return self._reach(browser, profile, patience)

    def _reach(self, browser: str, profile: str, patience: float) -> str:
        self.start()
        installed = self.desk.browsers()
        b = next((b for b in installed if b["id"] == browser), None) or (installed[0] if installed else None)
        if b is None or b["id"] == "firefox":
            raise DesktopError("Working in the background needs Brave, Chrome or Edge.")
        profile = profile or browsers.last_profile(b)
        key = f"{b['id']}/{profile}"
        known = self.pairs.get(key, "")
        if known and self.alive(known):
            return known
        word = secrets.token_hex(8)
        front = self.desk.foreground()
        def say_hello() -> None:
            subprocess.Popen([w for w in browsers.command(b, f"http://127.0.0.1:{self.port}/hello?n={word}", profile) if w != "--new-window"], close_fds=True)

        say_hello()
        end, left, quiet_from = time.monotonic() + patience, 4, 0.0
        found, again = "", time.monotonic() + patience / 3
        while time.monotonic() < end:
            with self.lock:
                if not found:
                    self.lock.wait(0.3)
                    found = self.greeted.pop(word, "")
                    quiet_from = time.monotonic()
            now = self.desk.foreground()
            if left and front and now and now.hwnd != front.hwnd and now.exe in browsers.EXES:
                left -= 1
                self.desk.focus(front.hwnd)  # opening the browser took the person's window away
            if not found and again and time.monotonic() > again:
                again = 0.0
                say_hello()  # a browser that was just starting itself drops the first page
            if found:
                if time.monotonic() - quiet_from > (2.5 if front else 0):
                    break
                time.sleep(0.2)
        if not found:
            name = next((p["name"] for p in b["profiles"] if p["folder"] == profile), profile or "used last")
            raise DesktopError(f'The add-on is not in the {b["name"]} profile "{name}" yet. Settings, Work in the background, shows how to add it.')
        self.pairs = {k: v for k, v in self.pairs.items() if v != found} | {key: found}
        self._save()
        return found

    def list(self) -> list[dict]:
        """Every profile on this computer that could have the add-on, for the Settings page."""
        out = []
        for b in self.desk.browsers():
            if b["id"] != "firefox":
                for p in b["profiles"] or [{"folder": "", "name": "Only profile"}]:
                    client = self.pairs.get(f"{b['id']}/{p['folder']}", "")
                    out.append({"browser": b["id"], "profile": p["folder"], "name": f"{b['name']}: {p['name']}", "has": bool(client),
                                "on": bool(client) and self.alive(client)})
        return out


class BackgroundDesk:
    """Web pages in the add-on's own tabs, with the same words as the real desktop."""

    platform = "windows"
    pictures = False

    def __init__(self, bridge: Bridge) -> None:
        self.bridge, self.real = bridge, bridge.desk
        self.where: dict[int, str] = {}  # tab -> add-on
        self.front = 0
        self.clip: str | None = ""  # its own: the person's clipboard is never touched
        self.files: list[str] = []
        self.held: set[str] = set()
        self.at = (0.0, 0.0)
        self._seen: dict[int, tuple[float, dict]] = {}
        self._gone: set[int] = set()

    def _ask(self, hwnd: int, do: str, **more):
        if hwnd not in self.where:
            raise DesktopError("That page was closed.")
        return self.bridge.ask(self.where[hwnd], do, tab=hwnd, **more)

    def _page(self, hwnd: int, name: str, *args):
        return self._ask(hwnd, "page", name=name, args=list(args))

    def _look(self, hwnd: int, fresh: float = 0.0) -> dict:
        at, seen = self._seen.get(hwnd, (0.0, {}))
        if not seen or time.monotonic() - at > fresh:
            for attempt in range(4):
                try:
                    seen = self._page(hwnd, "look")
                    if seen:
                        break
                except DesktopError:
                    if attempt == 3:
                        raise
                time.sleep(0.6)  # the page was just changing
            if not seen:
                raise DesktopError("I can't read that page.")
            self._seen[hwnd] = (time.monotonic(), seen)
        return seen

    # ------------------------------------------------------------ windows: each is one tab
    def open(self, target: str, browser: str = "", profile: str = "", timeout: float = 25.0) -> Win:
        target = target.strip().strip('"')
        if not browsers.is_web(target):
            raise DesktopError(f'"{target}" is not a web page. In the background I can only use web pages.')
        client = self.bridge.reach(browser, profile)
        tab = self.bridge.ask(client, "open", url=target if "://" in target else "https://" + target)["tab"]
        self.where[tab], self.front = client, tab
        return self.window(tab)

    def window(self, hwnd: int) -> Win | None:
        if hwnd not in self.where:
            return None
        now = self._ask(hwnd, "info")
        if now is None:
            return None
        _at, seen = self._seen.get(hwnd, (0, {}))
        return Win(hwnd, now["title"] or now["url"], "", 0, 0, seen.get("w", 1280), seen.get("h", 800))

    def windows(self) -> list[Win]:
        found = [w for w in (self.window(t) for t in list(self.where)) if w]
        return sorted(found, key=lambda w: w.hwnd != self.front)

    def foreground(self) -> Win | None:
        return self.window(self.front) if self.front else None

    def focus(self, hwnd: int) -> bool:
        if self.window(hwnd) is None:
            return False
        self.front = hwnd
        return True

    def show(self) -> None:
        """The page comes to the person: a human check, a sign-in or a question can only be answered there."""
        if self.front:
            self._ask(self.front, "show")

    def hide(self) -> None:
        for client in set(self.where.values()):
            self.bridge.ask(client, "hide")

    def close_all(self) -> None:
        for tab, client in list(self.where.items()):
            self.where.pop(tab)
            self.bridge.ask(client, "close", timeout=10, tab=tab)

    def place(self, hwnd: int, slot: str) -> None:
        pass

    def fit(self, hwnd: int) -> None:
        pass

    def page_box(self, _hwnd: int) -> None:
        return None

    def work_area(self) -> tuple[int, int, int, int]:
        return self.real.work_area()

    def browsers(self) -> list[dict]:
        return self.real.browsers()

    # ------------------------------------------------------------ reading
    def controls(self, hwnd: int) -> list[dict]:
        return self._look(hwnd)["controls"]

    def page_text(self, hwnd: int) -> str:
        return self._look(hwnd, 0.3)["text"].replace("\r\n", "\n")

    def names(self, hwnd: int) -> list[str]:
        seen = self._look(hwnd, 0.3)
        return [c["name"] for c in seen["controls"] if c["name"] and c["type"] in (50000, 50002, 50031)] + [f for f in seen["frames"] if f]

    def boxes(self, hwnd: int) -> list[Box]:
        return [Box(c["x"], c["y"], c["w"], c["h"], c["name"], c["value"], c["password"])
                for c in self._look(hwnd)["controls"] if c["type"] in (50003, 50004) and c["enabled"]]

    def chat_box(self, hwnd: int) -> Box | None:
        boxes = self.boxes(hwnd)
        seen = self._look(hwnd, 5)
        return pick_chat_box(boxes, Win(hwnd, "", "", 0, 0, seen["w"], seen["h"]))

    def focused(self) -> dict | None:
        c = next((c for c in self._look(self.front, 0.3)["controls"] if c["focus"]), None) if self.front in self.where else None
        return {"role": ROLES.get(c["type"], "AXGroup"), "title": c["name"], "password": c["password"], "x": c["x"], "y": c["y"], "w": c["w"],
                "h": c["h"]} if c else None

    def look(self, hwnd: int, picture: bool, longest: int = 1280) -> Look:
        seen = self._look(hwnd)
        rows = []
        for c in seen["controls"][:300]:
            rows.append({"n": len(rows) + 1, "role": "AXSecureTextField" if c["password"] else ROLES[c["type"]], "title": c["name"], "value": c["value"],
                         "enabled": c["enabled"], "x": c["x"], "y": c["y"], "w": max(1, c["w"]), "h": max(1, c["h"])})
        table = parse_table({"table": f"b{time.monotonic()}", "frame_seq": 0, "frame": [seen["w"], seen["h"]], "elements": rows})
        frame = Frame(b"", seen["w"], seen["h"], 0, display=DisplayGeometry(0, 0, 0, seen["w"], seen["h"], 1))
        return Look(Win(hwnd, seen["title"], "", 0, 0, seen["w"], seen["h"]), table, frame, focused=self.focused())

    def find_picture(self, _hwnd: int, _spot: dict) -> None:
        return None

    # ------------------------------------------------------------ acting: the same events as the real mouse and keyboard
    def post(self, e) -> None:
        if e.kind == "mouse_down":
            self.at = (e.x, e.y)
        elif e.kind == "mouse_up":
            self._press_at(*self.at)
        elif e.kind == "key_down":
            if e.key in {"control", "shift", "option", "command"}:
                self.held.add(e.key)
            else:
                self._key(e.key)
        elif e.kind == "key_up":
            self.held.discard(e.key)
        elif e.kind == "unicode":
            self._page(self.front, "write", e.text)

    def _press_at(self, x: float, y: float) -> None:
        """The steps name a point; here it is turned back into the control that was seen there."""
        _at, seen = self._seen.get(self.front, (0, {}))
        hits = [c for c in seen.get("controls", []) if c["x"] <= x <= c["x"] + c["w"] and c["y"] <= y <= c["y"] + c["h"]]
        exact = [c for c in hits if abs(c["x"] + c["w"] // 2 - x) <= 1 and abs(c["y"] + c["h"] // 2 - y) <= 1]
        if not hits:
            raise DesktopError("There is nothing to press at that place any more.")
        c = min(exact or hits, key=lambda c: c["w"] * c["h"])
        if not self._page(self.front, "press", c["ref"]):
            again = next((n for n in self._look(self.front)["controls"] if (n["name"], n["type"]) == (c["name"], c["type"])), None)
            if again is None or not self._page(self.front, "press", again["ref"]):
                raise DesktopError(f'"{c["name"][:60]}" went away before I could press it.')
        self._seen.pop(self.front, None)

    def _key(self, key: str) -> None:
        mods = sorted(self.held)
        self._seen.pop(self.front, None)
        if "control" in mods and key == "v":
            if self.files:
                self._page(self.front, "files", [{"name": Path(f).name, "type": mimetypes.guess_type(f)[0] or "application/octet-stream",
                                                  "data": base64.b64encode(Path(f).read_bytes()).decode()} for f in self.files])
            elif self.clip and not self._page(self.front, "write", self.clip.replace("\r\n", "\n")):
                raise DesktopError("No box has the cursor, so I can't paste.")
        elif "control" in mods and key == "c":
            self.clip = self._page(self.front, "copied", True) or self.clip
        elif "option" in mods and key == "left":
            self._ask(self.front, "back")
        elif key == "f5":
            self._ask(self.front, "reload")
        elif not self._page(self.front, "key", key, mods):
            raise DesktopError(f"I can't press {key} in the background.")

    def pointer(self) -> tuple[float, float]:
        return self.at

    def press_quietly(self, _control: dict) -> bool:
        return False

    def get_clipboard(self) -> str | None:
        if self.front in self.where:
            got = self._page(self.front, "copied", False)
            if got:
                self.clip = got
        return self.clip

    def set_clipboard(self, text: str) -> None:
        if self.front in self.where:
            self._page(self.front, "copied", False)  # what the page gave before is old now
        self.clip, self.files = text, []

    def set_clipboard_files(self, paths: list[str]) -> None:
        if sum(Path(p).stat().st_size for p in paths) > 25_000_000:
            raise DesktopError("In the background I can attach at most 25 MB. Do this task on the screen.")
        self.files = list(paths)

    # ------------------------------------------------------------ the computer itself
    def locked(self) -> bool:
        return False  # the pages go on behind the lock screen

    def keep_awake(self, on: bool) -> None:
        self.real.keep_awake(on)

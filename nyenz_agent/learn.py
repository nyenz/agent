"""Learning a job: watch the person do it once, or keep the way that worked. Both become an ordinary saved task.

What is typed is read from the box itself when it is finished, not key by key. Password boxes are never read: they become a step the person does.
"""

from __future__ import annotations

import logging
import queue
import re
import threading
import time

from .freefall.act.interrupt import UserInputMonitor
from .freefall.safety.killswitch import KillSwitch
from .reading import human_check, is_copy_button

log = logging.getLogger(__name__)
KEYS = {33: "pageup", 34: "pagedown", 35: "end", 36: "home", 37: "left", 38: "up", 39: "right", 40: "down", 46: "delete", 27: "escape",
        **{111 + n: f"f{n}" for n in range(1, 13)}}
ENTER, TAB, BACK = 13, 9, 8
MOVES = set(range(33, 41)) | {46}
MODIFIER_KEYS = {16, 17, 18, 20, 91, 92, *range(160, 166)}
MAX = 150


def same_words(text: str) -> str:
    """A command without the small differences: capitals, full stops, 'please'."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", re.sub(r"\b(please|do|run|start|the task)\b", " ", text.lower()))).strip()


def known_task(text: str, tasks: list[dict]) -> dict | None:
    """The saved task these words mean: its name, or the words it was learned from."""
    wanted = same_words(text)
    return next((t for t in tasks if wanted and wanted in {same_words(t["name"]), same_words(t.get("says") or "")}), None)


class Recorder:
    """Turns what the person does into steps."""

    def __init__(self, desk, changed=lambda: None) -> None:
        self.desk, self.changed = desk, changed
        self.steps: list[dict] = []
        self.error = ""
        self._labels: dict[int, str] = {}  # window -> its name in the steps
        self._seen: set[int] = set()  # windows that were open at the last action
        self._clicked_at = -99.0
        self._box: dict | None = None  # the box being typed in: {'key', 'info', 'before', 'value', 'window'}
        self._copied = ""
        self._events: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._monitor: UserInputMonitor | None = None
        self._thread: threading.Thread | None = None

    def know(self, windows: dict[int, str]) -> None:
        """Windows that the task has open already, by their names in it."""
        self._labels.update(windows)

    # ------------------------------------------------------------ on and off
    def start(self) -> Recorder:
        self._monitor = UserInputMonitor(KillSwitch(), on_user_input=self._heard).start()
        self.error = self._monitor.error or ""
        self._thread = threading.Thread(target=self._work, name="recorder", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> list[dict]:
        if self._monitor:
            self._monitor.stop()
        self._stop.set()
        if self._thread:
            self._thread.join(8)
        return self.steps

    def _heard(self, kind: str, code: int | None, _at: float) -> None:
        if kind in {"mouse_down", "key_down"}:  # the hook must answer at once, so the work is done elsewhere
            self._events.put((kind, code, self.desk.modifiers() if kind == "key_down" else set()))

    def _work(self) -> None:
        self._seen = {w.hwnd for w in self.desk.windows()}
        while not (self._stop.is_set() and self._events.empty()):
            try:
                kind, code, mods = self._events.get(timeout=0.15)
            except queue.Empty:
                self._read_box()
                continue
            try:
                self.handle(kind, code, mods)
            except Exception:
                log.exception("One action could not be recorded")
        self.finish_typing()

    # ------------------------------------------------------------ one action
    def handle(self, kind: str, code: int | None = None, mods: set[str] = frozenset()) -> None:
        if kind == "mouse_down":
            return self._click()
        if code in MODIFIER_KEYS or "win" in mods:
            return None
        if mods & {"ctrl", "alt"} and not {"ctrl", "alt"} <= mods:  # both together write a sign on many keyboards
            return self._combination(code, mods)
        if self._box is None and (code in KEYS or code in (ENTER, TAB, BACK)):
            win = self.desk.foreground()
            if win and code not in (TAB, BACK):
                self._add({"kind": "press", "keys": "return" if code == ENTER else KEYS[code]}, win)
            return None
        if code == TAB:
            return self.finish_typing()
        if code == ENTER and self._box and self._box["info"]["type"] != 50030 and "shift" not in mods:
            return self.finish_typing(enter=True)
        if code in KEYS and code not in MOVES:
            win = self.desk.foreground()
            self.finish_typing()
            return self._add({"kind": "press", "keys": KEYS[code]}, win) if win else None
        return self._typing(code)

    def _click(self) -> None:
        hit = self.desk.under_pointer()
        self.finish_typing()
        if not hit or hit["win"] is None or human_check("", "", [hit["name"]]):  # our own window, the taskbar, a human check
            return
        if hit["type"] in (50004, 50003, 50030):
            return  # a click into a box: what is typed there says it all
        name = hit["name"].strip()
        if not name:
            self._add({"kind": "me", "message": "Click the button without a name, as you did when you showed me, then press Continue."}, hit["win"])
            return
        step = {"kind": "button", "what": name[:80]}
        if hit.get("last"):
            step["pick"] = "last"
        self._add(step, hit["win"])
        self._clicked_at = time.monotonic()
        if is_copy_button(name):
            time.sleep(0.4)
            self._keep_copied(hit["win"], "clipboard")

    def _combination(self, code: int | None, mods: set[str]) -> None:
        if code is None or not (48 <= code <= 57 or 65 <= code <= 90 or code in KEYS or code in (ENTER, TAB)):
            return
        key = chr(code).lower() if 48 <= code <= 90 else {ENTER: "return", TAB: "tab"}.get(code) or KEYS[code]
        win = self.desk.foreground()
        if win is None:
            return
        if key in "vxzya" and "ctrl" in mods and len(key) == 1 and (self._box or self.desk.typing_box()):
            self._typing()  # part of filling in this box: its text is read afterwards
            return
        if key == "c" and "ctrl" in mods:
            time.sleep(0.3)
            self._keep_copied(win, "selection")
            return
        self.finish_typing()
        self._add({"kind": "press", "keys": "+".join([*sorted(mods), key])}, win)

    def _keep_copied(self, win, what: str) -> None:
        self._copied = (self.desk.get_clipboard() or "").replace("\r\n", "\n").strip()
        if self._copied:
            self._add({"kind": "copy", "what": what, "save": "Copied"}, win)

    # ------------------------------------------------------------ typing
    def _typing(self, code: int | None = None) -> None:
        now = self.desk.typing_box()
        if now is None:
            return
        if self._box is None or self._box["key"] != now["key"]:
            self.finish_typing()
            if now["win"] is None:
                return
            if now["password"]:
                message = "Type your password yourself, then press Continue."
                if not self.steps or self.steps[-1].get("message") != message:
                    self._add({"kind": "me", "message": message}, now["win"])
                return
            before = now["before"]
            if code and 48 <= code <= 90 and before.lower().endswith(chr(code).lower()):
                before = before[:-1]  # the first letter is there already when the box is read
            self._box = {"key": now["key"], "info": now, "before": before, "value": "", "window": now["win"]}
        self._read_box()

    def _read_box(self) -> None:
        if self._box:
            value = self.desk.box_value(self._box["info"])
            if value:  # a chat empties its box as soon as Enter is pressed: the last words stay
                self._box["value"] = value.replace("\r\n", "\n").replace("\r", "\n")

    def finish_typing(self, enter: bool = False) -> None:
        box, self._box = self._box, None
        if box is None:
            return
        text, before = box["value"], box["before"]
        if box["info"]["type"] == 50030 and before and text.startswith(before):
            text = text[len(before):]  # a document: only what was added
        text = text.strip("\n")
        if not text.strip() or (text == before and not enter):
            return
        name = box["info"]["name"].strip()
        if re.search(r"address|url", name, re.I) and enter:
            self._add({"kind": "press", "keys": "ctrl+l"}, box["window"])
            name = ""
        if self._copied and self._copied in text:
            text = text.replace(self._copied, "{{Copied}}")
        else:
            text = text.replace("{{", "{ {")
        self._add({"kind": "type", "text": text, **({"what": name[:80]} if name else {}), **({"enter": True} if enter else {})}, box["window"])

    # ------------------------------------------------------------ steps and their windows
    def _add(self, step: dict, win) -> None:
        if len(self.steps) >= MAX:
            return
        open_now = {w.hwnd for w in self.desk.windows()}
        if win.hwnd not in self._labels:
            came_by_itself = win.hwnd not in self._seen and time.monotonic() - self._clicked_at < 8
            if came_by_itself:
                self._labels[win.hwnd] = ""  # the last click opened it, and will again
            else:
                origin = self.desk.origin(win)
                label = f"{origin.pop('name')[:40]}"
                while label in self._labels.values():
                    label += " 2"
                self._labels[win.hwnd] = label
                self.steps.append({"kind": "open", "window": label, "slot": "as_is", **origin})
        self._seen = open_now
        label = self._labels[win.hwnd]
        self.steps.append(step | ({"window": label} if label else {}))
        self.changed()


# ---------------------------------------------------------------- keeping a way that worked
def step_from(cmd, name: str, role: str, asked: bool) -> dict | None:
    """One thing the AI did, as a fixed step. None: it can't be repeated safely (a click on a bare point)."""
    ask = {"ask": True} if asked else {}
    if cmd.verb in {"el_press", "el_focus"} and name:
        return {"kind": "button", "what": name[:80], **ask}
    if cmd.verb == "el_type" and name:
        return {"kind": "type", "what": name[:80], "text": cmd.args["text"].replace("{{", "{ {"), **ask}
    if cmd.verb == "type":
        return {"kind": "type", "text": cmd.args["text"].replace("{{", "{ {"), **ask}
    if cmd.verb == "press":
        return {"kind": "press", "keys": "+".join({"control": "ctrl", "option": "alt"}.get(k, k) for k in cmd.args["keys"]), **ask}
    if cmd.verb == "open":
        return {"kind": "open", "what": cmd.args["text"], "slot": "as_is"}
    if cmd.verb == "scroll":
        return {"kind": "press", "keys": "pagedown" if cmd.args.get("dy", 1) > 0 else "pageup"}
    return None

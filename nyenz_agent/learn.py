"""Learning a job: watch the person do it once, or keep the way that worked. Both become an ordinary saved task.

What is typed is read from the box itself when it is finished, not key by key. Password boxes are never read: they become a step the person does.
"""

from __future__ import annotations

import copy
import logging
import queue
import re
import threading
import time

from . import models
from .browsers import EXES
from .freefall.act.interrupt import UserInputMonitor
from .freefall.safety.killswitch import KillSwitch
from .reading import extract_answer, human_check, is_copy_button, same_answer, squash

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


CHAT_WORDS = re.compile(r"\b(message|prompt|ask|chat|reply|talk to|how can i help|write your)\b", re.I)
SEND = re.compile(r"^(send|submit)\b", re.I)
MENU = {50011, 50013, 50007, 50002}  # lines of a menu
EDIT_MENU = re.compile(r"^(paste|copy|cut|select all|undo|redo|force paste|emoji)\b", re.I)


class Recorder:
    """Turns what the person does into steps, by what it means: asking a chat, waiting for its answer, copying that answer, pasting it."""

    def __init__(self, desk, changed=lambda: None) -> None:
        self.desk, self.changed = desk, changed
        self.steps: list[dict] = []
        self.error = ""
        self.paused = False
        self._labels: dict[int, str] = {}  # window -> its name in the steps
        self._seen: set[int] = set()  # windows that were open at the last action
        self._clicked_at = -99.0
        self._box: dict | None = None  # the box being typed in: {'key', 'info', 'before', 'value', 'window', 'chat', 'page'}
        self._saved: dict[str, str] = {}  # what was copied so far, by its name in the steps
        self._chats: dict[int, dict] = {}  # window -> the last question there: {'question', 'before', 'taken', 'n'}
        self._model: dict[int, tuple[str, str]] = {}  # window -> the model it was on when something was sent
        self._picking = 0  # the window whose model menu is open
        self._right: dict | None = None  # what was right-clicked just now
        self._past: list[tuple] = []  # how it was before each action, for Undo
        self._raw: queue.Queue = queue.Queue()
        self._events: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._monitor: UserInputMonitor | None = None
        self._threads: list[threading.Thread] = []

    def know(self, windows: dict[int, str]) -> None:
        """Windows that the task has open already, by their names in it."""
        self._labels.update(windows)

    # ------------------------------------------------------------ on and off
    def start(self) -> Recorder:
        self._monitor = UserInputMonitor(KillSwitch(), on_user_input=self._heard).start()
        self.error = self._monitor.error or ""
        self._threads = [threading.Thread(target=run, name=name, daemon=True) for run, name in ((self._look, "recorder-look"), (self._work, "recorder"))]
        for t in self._threads:
            t.start()
        return self

    def stop(self) -> list[dict]:
        if self._monitor:
            self._monitor.stop()
        self._stop.set()
        for t in self._threads:
            t.join(8)
        return self.steps

    def _heard(self, kind: str, code: int | None, _at: float) -> None:
        if self.paused or kind not in {"mouse_down", "right_down", "key_down"}:
            return
        # the hook must answer at once, so the looking is done elsewhere
        self._raw.put((kind, code, self.desk.pointer() if kind != "key_down" else self.desk.modifiers()))

    def _look(self) -> None:
        """Sees what is under the mouse the moment it is pressed, before the page changes. The rest may take its time."""
        while not (self._stop.is_set() and self._raw.empty()):
            try:
                kind, code, more = self._raw.get(timeout=0.15)
            except queue.Empty:
                continue
            if kind != "key_down":
                try:
                    more = self.desk.under_pointer(more)
                except Exception:
                    log.exception("I could not see what was clicked")
                    continue
            self._events.put((kind, code, more))

    def _work(self) -> None:
        self._seen = {w.hwnd for w in self.desk.windows()}
        while not (self._stop.is_set() and self._raw.empty() and self._events.empty()):
            try:
                kind, code, more = self._events.get(timeout=0.15)
            except queue.Empty:
                self._read_box()
                continue
            try:
                self.handle(kind, code, more)
            except Exception:
                log.exception("One action could not be recorded")
        try:
            self.finish()
        except Exception:
            log.exception("The end of the recording could not be read")

    def finish(self) -> None:
        self.finish_typing()
        for hwnd in list(self._chats):  # the last answers were waited for too, also when nothing was copied
            win = self.desk.window(hwnd)
            if win:
                self._answered(win, self.desk.page_text(hwnd))

    # ------------------------------------------------------------ undo
    def _state(self) -> tuple:
        return copy.deepcopy((self.steps, self._labels, self._saved, self._chats, self._model))

    def undo(self) -> None:
        """The last thing the person did is forgotten, with what came along with it."""
        self._box = None
        if self._past:
            self.steps, self._labels, self._saved, self._chats, self._model = self._past.pop()
            self.changed()

    # ------------------------------------------------------------ one action
    def handle(self, kind: str, code: int | None = None, more=None) -> None:
        before = self._state()
        if kind == "mouse_down":
            self._click(more or self.desk.under_pointer())
        elif kind == "right_down":
            self._right = (more or self.desk.under_pointer() or {}) | {"at": time.monotonic()}
        else:
            self._key(code, more or set())
        if self.steps != before[0]:
            self._past = [*self._past[-60:], before]

    def _key(self, code: int | None, mods: set[str]) -> None:
        if code in MODIFIER_KEYS or "win" in mods:
            return None
        if mods & {"ctrl", "alt"} and not {"ctrl", "alt"} <= mods:  # both together write a sign on many keyboards
            return self._combination(code, mods)
        if self._box is None and (code in KEYS or code in (ENTER, TAB, BACK)):
            win = self.desk.foreground()
            if self._picking:
                self._picking = 0  # Escape closes the model menu
            elif win and code not in (TAB, BACK):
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

    def _click(self, hit: dict | None) -> None:
        name = ((hit or {}).get("name") or "").strip()
        right, self._right = self._right, None
        if right and hit and time.monotonic() - right["at"] < 20 and (hit["type"] in MENU or EDIT_MENU.match(name)):
            return self._from_menu(name, right)
        box = self._box
        if box and box["chat"] and hit and hit["win"] is not None and (SEND.match(name) or self._emptied(box)):
            return self.finish_typing(enter=True)  # the site's own Send button
        self.finish_typing()
        if not hit or hit["win"] is None or human_check("", "", [name]):  # our own window, the taskbar, a human check
            return None
        win, type_of = hit["win"], hit["type"]
        if self._picking:
            if type_of in MENU or (type_of == 50000 and self._menu_line(hit)):
                return None  # choosing a model: which one it became is read when something is sent
            self._picking = 0
        if type_of in (50004, 50003, 50030):
            return None  # a click into a box: what is typed there says it all
        if name and win.exe in EXES and models.model_button([_as_control(hit)], win, self.desk.chat_box(win.hwnd)):
            self._picking = win.hwnd
            return None
        if not name:
            if not hit.get("press"):
                return None  # an empty part of the page
            near = hit.get("near", "")
            if hit.get("spot"):
                self._add({"kind": "button", "spot": hit["spot"], **({"what": near} if near else {})}, win)
            else:
                self._add({"kind": "me", "message": "Click the button without a name, as you did when you showed me, then press Continue."}, win)
            self._clicked_at = time.monotonic()
            return None
        if is_copy_button(name):
            return self._copy_button(name, hit)
        self._add(_button(name, hit), win)
        self._clicked_at = time.monotonic()
        return None

    @staticmethod
    def _menu_line(hit: dict) -> bool:
        return bool(re.match(r"(effort|thinking|reasoning|more models|low|medium|high|extra high|max)\b", hit["name"], re.I)) or bool(models._NAME.search(hit["name"]))

    def _emptied(self, box: dict) -> bool:
        """Was the message sent by this click? Then its box is empty a moment later."""
        if not box["value"].strip():
            return False
        time.sleep(0.4)
        return squash(box["value"])[:40] not in squash(self.desk.box_value(box["info"]) or "")

    def _from_menu(self, name: str, right: dict) -> None:
        """A line of the right-click menu."""
        time.sleep(0.35)  # the menu closes and the page gets the keyboard back
        if re.match(r"(force )?paste\b", name, re.I):
            return self._typing(pasted=True)
        if re.match(r"copy\b(?! (link|image|video|address))", name, re.I) and right.get("win"):
            return self._keep_copied(right["win"], "selection")
        if EDIT_MENU.match(name):
            return self._typing() if self._box else None
        if right.get("win"):
            what = f'"{right["name"][:60]}"' if right.get("name") else "the same place"
            self._add({"kind": "me", "message": f'Right-click {what} and choose "{name[:60]}", then press Continue.'}, right["win"])
        return None

    def _combination(self, code: int | None, mods: set[str]) -> None:
        if code is None or not (48 <= code <= 57 or 65 <= code <= 90 or code in KEYS or code in (ENTER, TAB)):
            return
        key = chr(code).lower() if 48 <= code <= 90 else {ENTER: "return", TAB: "tab"}.get(code) or KEYS[code]
        win = self.desk.foreground()
        if win is None:
            return
        if key == "c" and "ctrl" in mods:
            time.sleep(0.3)
            self._keep_copied(win, "selection")
            return
        if key in "vxzya" and "ctrl" in mods and len(key) == 1 and (self._box or self.desk.typing_box()):
            self._typing(pasted=key == "v")  # part of filling in this box: its text is read afterwards
            return
        self.finish_typing()
        self._add({"kind": "press", "keys": "+".join([*sorted(mods), key])}, win)

    # ------------------------------------------------------------ copying: whose words were they?
    def _clip(self) -> str:
        return (self.desk.get_clipboard() or "").replace("\r\n", "\n").strip()

    def _copy_button(self, name: str, hit: dict) -> None:
        win = hit["win"]
        time.sleep(0.45)
        got = self._clip()
        if not got or self._from_chat(win, got, hit):
            return
        self._add(_button(name, hit), win)
        self._add({"kind": "copy", "what": "clipboard", "save": self._name("Copied", got)}, win)

    def _keep_copied(self, win, what: str) -> None:
        got = self._clip()
        if got and not self._from_chat(win, got, None):
            self._add({"kind": "copy", "what": what, "save": self._name("Copied", got)}, win)

    def _from_chat(self, win, got: str, hit: dict | None) -> bool:
        """The chat's answer, its code, its side panel or the person's own message, each kept as what it is."""
        chat = self._chats.get(win.hwnd)
        if not chat:
            return False
        if squash(got) == squash(chat["question"]):
            self._add({"kind": "copy", "what": "mine", "save": self._name("My message", got)}, win)
            return True
        answer = extract_answer(chat["before"], self.desk.page_text(win.hwnd), chat["question"])
        if same_answer(got, answer):
            self._take(win, chat, got)
            return True
        if hit is None:
            return False  # a part that was selected by hand
        if squash(got) and squash(got) in squash(answer):  # a Copy button above the answer's own one belongs to a piece of code in it
            self._take(win, chat, got, "code" if hit.get("nth") and not hit.get("last") else "")
            return True
        if hit.get("x", 0) > win.x + win.w * 0.5 and answer:
            self._take(win, chat, got, "panel")
            return True
        return False

    def _name(self, name: str, text: str) -> str:
        """A name for saved words. The same words again keep their name."""
        for old, kept in self._saved.items():
            if kept == text:
                return old
        full, n = name, 2
        while full in self._saved:
            full, n = f"{name} {n}", n + 1
        self._saved[full] = text
        return full

    def _take(self, win, chat: dict, text: str, part: str = "") -> None:
        """Wait for this answer and save it. Once for each kind, however often it is copied."""
        done = chat["taken"].get(part)
        if done:
            self._saved[done] = text
            return
        label = self._labels.get(win.hwnd) or "Chat"
        n = f" {chat['n']}" if chat["n"] > 1 else ""
        name = f"{label} answer{n}{' ' + part if part else ''}"[:60]
        chat["taken"][part] = name
        self._saved[name] = text
        self._add({"kind": "read", "save": name, **({"take": part} if part else {})}, win)

    def _answered(self, win, page: str) -> None:
        """The person waited for this answer, even when nothing was copied: the task does so too."""
        chat = self._chats.get(win.hwnd)
        if chat and not chat["taken"]:
            answer = extract_answer(chat["before"], page, chat["question"])
            if answer:
                self._take(win, chat, answer)

    # ------------------------------------------------------------ typing
    def _typing(self, code: int | None = None, pasted: bool = False) -> None:
        now = self.desk.typing_box()
        if now is None:
            return
        self._picking = 0
        if self._box is None or self._box["key"] != now["key"]:
            self.finish_typing()
            win = now["win"]
            if win is None:
                return
            if now["password"]:
                message = "Type your password yourself, then press Continue."
                if not self.steps or self.steps[-1].get("message") != message:
                    self._add({"kind": "me", "message": message}, win)
                return
            before = now["before"]
            if code and 48 <= code <= 90 and before.lower().endswith(chr(code).lower()):
                before = before[:-1]  # the first letter is there already when the box is read
            clip = self._clip() if pasted else ""
            if clip and clip in before.replace("\r\n", "\n").replace("\r", "\n"):
                before = before.replace("\r\n", "\n").replace("\r", "\n").replace(clip, "", 1)  # the paste was quicker than this look
            chat = self._is_chat(win, now)
            self._box = {"key": now["key"], "info": now, "before": before, "value": "", "window": win, "chat": chat,
                         "page": self.desk.page_text(win.hwnd) if chat else ""}
            self._read_box()
            if chat and self._box["value"].strip():  # what is being typed stands on the page too, below the last answer
                self._box["page"] = without(self._box["page"], self._box["value"])
            return
        self._read_box()

    def _is_chat(self, win, box: dict) -> bool:
        if win.exe not in EXES or box["type"] == 50030:
            return False
        found = self.desk.chat_box(win.hwnd)
        return bool(found) and found.name.strip() == box["name"].strip() and bool(CHAT_WORDS.search(box["name"]))

    def _read_box(self) -> None:
        if self._box:
            value = self.desk.box_value(self._box["info"])
            if value:  # a chat empties its box as soon as Enter is pressed: the last words stay
                self._box["value"] = value.replace("\r\n", "\n").replace("\r", "\n")

    def finish_typing(self, enter: bool = False) -> None:
        box, self._box = self._box, None
        if box is None:
            return
        text, before, win = box["value"], box["before"], box["window"]
        if box["info"]["type"] == 50030 and before and text.startswith(before):
            text = text[len(before):]  # a document: only what was added
        text = text.strip("\n")
        if not text.strip() or (text == before and not enter):
            return
        name = box["info"]["name"].strip()
        words = self._with_names(text)
        if box["chat"] and enter and self._labels.get(win.hwnd, "?"):
            self._answered(win, box["page"])
            self._note_model(win)
            self._add({"kind": "send", "text": words}, win)
            n = self._chats.get(win.hwnd, {}).get("n", 0) + 1
            self._chats[win.hwnd] = {"question": text, "before": without(box["page"], text), "taken": {}, "n": n}
            return
        if re.search(r"address|url", name, re.I) and enter:
            self._add({"kind": "press", "keys": "ctrl+l"}, win)
            name = ""
        self._add({"kind": "type", "text": words, **({"what": name[:80]} if name else {}), **({"enter": True} if enter else {})}, win)

    def _with_names(self, text: str) -> str:
        """Copied words become {{their name}}, so the task pastes what it finds, not what was there when it was shown."""
        marks: list[str] = []
        for name, words in sorted(self._saved.items(), key=lambda i: -len(i[1])):
            if len(words) > 1 and words in text:
                text = text.replace(words, f"\0{len(marks)}\0")
                marks.append(name)
            elif len(words) > 1 and squash(words) and squash(words) == squash(text):  # the box shows the same words with other spaces
                text = f"\0{len(marks)}\0"
                marks.append(name)
        text = text.replace("{{", "{ {")
        for n, name in enumerate(marks):
            text = text.replace(f"\0{n}\0", "{{" + name + "}}")
        return text

    def _note_model(self, win) -> None:
        """The model that the person had chosen belongs to the job."""
        now = models.current(self.desk, win)
        if now[0] and now != self._model.get(win.hwnd):
            self._model[win.hwnd] = now
            self._add({"kind": "model", "model": now[0], **({"effort": now[1]} if now[1] else {})}, win)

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


def without(page: str, draft: str) -> str:
    """The page's text without the words that stand in the message box. Only whole lines count: a single typed letter is everywhere."""
    lines, own = page.split("\n"), [w for w in draft.strip().split("\n") if w.strip()]
    for at in range(len(lines) - len(own), -1, -1):
        if own and [x.strip() for x in lines[at : at + len(own)]] == [w.strip() for w in own]:
            return "\n".join(lines[:at] + lines[at + len(own):])
    return "".join(page.rsplit(draft, 1)) if len(draft.strip()) > 12 else page


def _button(name: str, hit: dict) -> dict:
    step = {"kind": "button", "what": name[:80]}
    if hit.get("last"):
        step["pick"] = "last"
    elif hit.get("nth"):
        step["nth"] = hit["nth"]
    return step


def _as_control(hit: dict) -> dict:
    return {"name": hit["name"], "type": hit["type"], "enabled": True, "x": hit.get("x", 0), "y": hit.get("y", 0), "w": 1, "h": 1}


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

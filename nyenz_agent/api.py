"""What the app's screens may ask for. Every call answers {ok, ...} or {ok: false, error: plain words}."""

from __future__ import annotations

import copy
import functools
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from . import APP_NAME, __version__, accounts, browsers, keys, laptop, learn, models, speedtest, updater, voice
from . import steps as steps_mod
from .background import why_not
from .brains import ONLINE, BrainError, Brains
from .desktop import autostart
from .desktop.base import DesktopError
from .local_ai import MODELS, LocalAI
from .logs import log_path
from .paths import data_dir, old_results_dir
from .runner import OPEN, Runner
from .store import Folder, Settings, read_json, write_json

log = logging.getLogger(__name__)
PLAIN = (ValueError, DesktopError, BrainError, updater.UpdateError, steps_mod.StepFailed)


def call(fn):
    @functools.wraps(fn)
    def inner(self, *args):
        try:
            result = fn(self, *args)
            return {"ok": True, **(result if isinstance(result, dict) else {})}
        except PLAIN as exc:
            return {"ok": False, "error": str(exc)}
        except Exception:
            log.exception("A screen request failed: %s", fn.__name__)
            return {"ok": False, "error": "That didn't work. The details are in the log (Settings, Open log)."}

    return inner


class Api:
    def __init__(self, desk, settings: Settings | None = None, notify=None, watch_input: bool = True, speed: float = 1.0) -> None:
        self._settings = settings or Settings()
        self._engine = LocalAI(self._settings)
        self._brains = Brains(self._settings, self._engine)
        self._notify = notify or (lambda _t, _m: None)
        self._speed = speed
        self._runner = Runner(desk, self._brains, self._settings, self._notify, watch_input, speed)
        self._tasks = Folder("tasks")
        self._tasks.empty_old()
        self._recorder: learn.Recorder | None = None
        self._armed = False  # Show me once was pressed; the watching itself begins with Start
        self._learned: dict | None = None  # what was just shown, until the window has taken it
        self._put_away = ""  # the question whose small bar was closed with the X
        self._laptop = laptop.Laptop()
        self._voice = voice.Voice(self._runner.bump)
        self._news: list[dict] = []  # accounts that became ready, for the window
        threading.Thread(target=self._timer_loop, name="timers", daemon=True).start()
        self._scan = desk.browsers  # the browsers and profiles on this computer
        self._test: dict | None = None
        self._update: dict = {"state": "", "version": "", "notes": "", "percent": 0, "error": ""}
        self._release: updater.Release | None = None
        note = Path(sys.executable).parent / "update-went-back.txt"
        self._went_back = note.read_text(encoding="utf-8", errors="replace").strip()[:20] if getattr(sys, "frozen", False) and note.is_file() else ""
        self._window = None
        self._quit = lambda: None
        self._hidden = lambda: False  # closed to the icon beside the clock
        self._unseen = lambda: False  # closed or minimised
        self._in_front = lambda: True  # the app's own window is the one the person looks at
        self._step_aside = lambda: None  # minimise the app's window
        self._come_back = lambda: None  # bring it to the front
        self._drag_bar = lambda: None
        self._size_bar = lambda _w, _h: None
        self._runner.start()

    # ------------------------------------------------------------ what the screens show
    @call
    def poll(self, stamp="", page="desk"):
        """What the open window asks again and again. Nothing new: a few bytes go back.

        Nobody looking: nothing is read (only the very first time, so the screens can start)."""
        if stamp and self._unseen():
            return {"hidden": True, "same": True}
        now = self._state(page == "desk") | {"full": self._full()}
        new = hashlib.blake2b(json.dumps(now, sort_keys=True, default=str).encode(), digest_size=12).hexdigest()
        return {"same": True} if stamp == new else now | {"stamp": new}

    def _full(self) -> dict | None:
        """The running task with its steps and log."""
        r = self._runner
        with r.lock:
            run = copy.deepcopy(r.items.get(r.current))
        return run | {"labels": [steps_mod.describe(s) for s in run["steps"]]} if run else None

    @call
    def state(self):
        return self._state(True)

    def _state(self, with_desk: bool) -> dict:
        r = self._runner
        with r.lock:
            runs = sorted(r.items.values(), key=lambda i: i["created"], reverse=True)[:200]
            rows = [{k: run.get(k) for k in
                     ("background", "id", "name", "status", "at", "now", "error", "ask", "created", "ended", "source", "step_since", "learned", "wake_at")} 
                    | {"total": len(run["steps"]), "can_keep": self._can_keep(run),
                       "can_learn": bool(run.get("way")) and len(run["steps"]) == 1 and run["status"] == "done"}
                    for run in runs]
            rows = copy.deepcopy(rows)
        test = {k: v for k, v in self._test.items() if k != "stop"} if self._test else None
        return {"app": APP_NAME, "version": __version__, "revision": r.revision, "paused": r.paused, "current": r.current, "runs": rows,
                "settings": dict(self._settings.data), "local": self._engine.status(), "test": test, "update": dict(self._update),
                "online": [{"id": k, "name": v["name"], "company": v["company"], "has_key": bool(keys.load(k)),
                            "resting": max(0, round(self._brains.online[k].resting_until - time.time()))} for k, v in ONLINE.items()],
                "brain": self._brain_line(), "warning": r.input_warning, "went_back": self._went_back, "desk": self._desk() if with_desk else r._desk_seen[1],
                "voice": self._voice.status(), "accounts": r.accounts.all(), "news": self._news[-5:], "heavy": self._full_note(),
                "recording": self._recording(), "learned": self._learned,
                "old_results": bool(old_results_dir())}

    def _desk(self) -> dict:
        try:
            return self._runner.desk_view()
        except Exception:  # a window closed while it was read; the next look is in a moment
            return self._runner._desk_seen[1]

    def _brain_line(self) -> dict:
        for brain in self._brains.order():
            if not brain.ready():
                return {"name": brain.name, "ready": True}
        return {"name": "", "ready": False}

    @call
    def run(self, run_id):
        with self._runner.lock:
            run = copy.deepcopy(self._runner._get(run_id))
        return {"run": run | {"labels": [steps_mod.describe(s) for s in run["steps"]]}}

    @call
    def browsers(self):
        return {"browsers": [{k: b[k] for k in ("id", "name", "profiles")} for b in self._scan()]}

    @call
    def window_buttons(self):
        """The buttons of the window behind this one, so a Press a button step needs no typing."""
        desk = self._runner.desk
        win = next((w for w in desk.windows() if not w.minimized), None)
        if win is None:
            raise ValueError("Open the window with the button first, then come back here.")
        names = dict.fromkeys(c["name"].strip()[:80] for c in steps_mod.pressable(desk.controls(win.hwnd)))
        return {"window": win.title[:80], "buttons": list(names)[:80]}

    @call
    def step_by(self, run_id, index, who):
        self._runner.step_by(run_id, int(index), str(who))

    # ------------------------------------------------------------ doing things
    @call
    def start_task(self, text):
        text = str(text or "").strip()
        if not text:
            raise ValueError("Write what I should do first.")
        known = learn.known_task(text, self._tasks.all())
        if known:  # shown or learned before: no thinking needed
            return {"id": self._runner.add(known["name"], known["steps"], f"task:{known['id']}", background=bool(known.get("background"))), "known": known["name"]}
        return {"id": self._runner.add(text.splitlines()[0][:80], [{"kind": "do", "text": text}], "task")}

    @call
    def start_steps(self, name, steps, task_id="", background=False):
        return {"id": self._runner.add(str(name or "Task"), steps, f"task:{task_id}" if task_id else "saved", background=bool(background))}

    @call
    def start_chats(self, plan):
        steps = steps_mod.chat_steps(plan)
        write_json(data_dir() / "last_chats.json", plan)
        title = {"same": "Ask", "each": "Ask", "pass": "Pass along"}[plan["mode"]] + ": " + (str(plan.get("question") or "") or "a question per chat")
        return {"id": self._runner.add(re.sub(r"\s+", " ", title)[:80], steps, "chats", plan, bool(plan.get("background")))}

    @call
    def last_chats(self):
        return {"plan": read_json(data_dir() / "last_chats.json", {})}

    @call
    def reply(self, run_id, answer):
        self._runner.reply(run_id, str(answer or "")[:2000])

    @call
    def pause(self, on):
        self._runner.set_paused(bool(on))

    @call
    def stop(self, run_id):
        self._runner.stop(run_id)

    @call
    def again(self, run_id, from_start):
        self._runner.again(run_id, bool(from_start))

    @call
    def delete_run(self, run_id):
        self._runner.delete(run_id)

    @call
    def restore_run(self, run_id):
        self._runner.restore(run_id)

    # ------------------------------------------------------------ the browser add-on
    @call
    def show_page(self, run_id):
        self._runner.show_page(run_id)

    @call
    def addon(self):
        """The browser profiles and whether the add-on is in them."""
        self._runner.bridge.start()
        return {"profiles": self._runner.bridge.list(), "folder": str(self._runner.bridge.folder())}

    @call
    def addon_page(self, browser, profile):
        """The browser's own page for add-ons, in this profile."""
        b = next((b for b in self._scan() if b["id"] == browser), None)
        if b is None:
            raise ValueError("That browser is not on this computer.")
        subprocess.Popen(browsers.command(b, "chrome://extensions/", str(profile)), close_fds=True)

    @call
    def addon_check(self, browser, profile):
        """Say hello to the add-on in this profile."""
        self._runner.bridge.reach(str(browser), str(profile), 12)

    # ------------------------------------------------------------ accounts and their timers
    def _full_note(self) -> str:
        """Why it may be slow right now. '' when the laptop has room."""
        used = self._laptop.memory_percent()
        return f"the memory is {round(used / 2) * 2}% full, so it is slow" if used >= 90 else ""

    @call
    def save_account(self, item):
        return {"account": self._changed(self._runner.accounts.save(item))}

    @call
    def delete_account(self, account_id):
        self._runner.accounts.folder.delete(account_id)
        self._runner.bump()

    @call
    def restore_account(self, account_id):
        self._runner.accounts.folder.restore(account_id)
        self._runner.bump()

    @call
    def set_timer(self, account_id, minutes=0, words=""):
        """When this account is ready again: after so many minutes, or as the site says it ('resets 3 PM'). 0: ready now."""
        when = 0.0
        if words:
            when = accounts.reset_time(str(words)) or accounts.reset_time(f"until {words}") or 0.0
            if not when:
                raise ValueError("I don't understand that time. Examples: 3:40 PM, Monday 9 AM, in 2 hours")
        elif minutes:
            when = time.time() + max(1, min(60 * 24 * 40, int(minutes))) * 60
        return {"account": self._changed(self._runner.accounts.set_timer(account_id, when))}

    def _changed(self, item: dict) -> dict:
        self._runner.bump()
        return item

    @call
    def start_account(self, account_id, what):
        """Try an account from its card: 'signin' or 'signout'."""
        a = self._runner.accounts.get(account_id)
        if a is None or what not in {"signin", "signout"}:
            raise ValueError("That account is no longer in the list.")
        step = {"kind": what, "account": a["id"]} | ({"window": a["name"]} if what == "signin" else {})
        return {"id": self._runner.add(f"{'Sign in' if what == 'signin' else 'Sign out'}: {a['name']}", [step], "account")}

    @call
    def wake_now(self, run_id):
        self._runner.wake_now(run_id)

    def _timer_loop(self) -> None:
        first = True
        while True:
            try:
                ready = self._runner.accounts.became_ready()
                if ready:
                    names = " and ".join([", ".join(a["name"] for a in ready[:-1]), ready[-1]["name"]] if len(ready) > 1 else [ready[0]["name"]])
                    text = f"{names} became ready while you were away." if first else f"{names} should be ready again."
                    self._news.append({"t": time.time(), "text": text, "ids": [a["id"] for a in ready]})
                    self._notify("Ready again", text)
                    self._runner.bump()
            except Exception:
                log.exception("The account timers could not be read")
            first = False
            time.sleep(20 if self._speed == 1.0 else 0.3)

    # ------------------------------------------------------------ the laptop
    @call
    def laptop(self):
        return self._laptop.look()

    @call
    def space(self):
        return {"parts": laptop.space()}

    @call
    def clean_space(self, part):
        """Only what can be missed: the log, or the finished tasks (they stay in the bin for 90 days)."""
        if part == "logs":
            for path in log_path().parent.glob("agent.log.*"):
                path.unlink(missing_ok=True)
            if log_path().is_file():
                os.truncate(log_path(), 0)
        elif part == "data":
            for run in [r for r in list(self._runner.items.values()) if r["status"] not in OPEN]:
                self._runner.delete(run["id"])
        else:
            raise ValueError("That can't be cleaned from here.")

    # ------------------------------------------------------------ learning a job
    def _recording(self) -> dict | None:
        if not (self._armed or self._recorder):
            return None
        r = self._recorder
        return {"state": "ready" if r is None else "paused" if r.paused else "on", "steps": [steps_mod.describe(s) for s in list(r.steps)] if r else []}

    @call
    def record(self):
        """Get ready to watch. The app steps aside and a small bar with Start stays on top; nothing is watched before Start."""
        if self._recorder or self._armed:
            raise ValueError("I am ready to watch already. Press Start on the small bar.")
        if self._runner.busy():
            raise ValueError("Wait until the tasks are finished, so I only see what you do.")
        self._armed = self._runner.recording = True
        self._runner.bump()
        self._step_aside()

    @call
    def record_start(self):
        if self._recorder:
            self._recorder.paused = False
            self._runner.bump()
            return
        if not self._armed:
            raise ValueError("Press Show me once first.")
        recorder = learn.Recorder(self._runner.desk, self._runner.bump).start()
        if recorder.error:
            log.error("Recording failed: %s", recorder.error)
            recorder.stop()
            self._end_recording()
            self._come_back()
            raise ValueError("Windows did not let me watch the mouse and keyboard. Close the app fully, open it again and try once more.")
        self._recorder, self._armed = recorder, False
        self._runner.bump()

    @call
    def record_pause(self):
        if self._recorder:
            self._recorder.paused = True
            self._runner.bump()

    @call
    def record_undo(self):
        if self._recorder:
            self._recorder.undo()

    @call
    def record_cancel(self):
        """Nothing is kept."""
        recorder = self._recorder
        self._end_recording()
        if recorder:
            recorder.stop()
        self._come_back()

    def _end_recording(self) -> None:
        self._recorder, self._armed, self._runner.recording = None, False, False
        self._runner.wake.set()
        self._runner.bump()

    @call
    def stop_record(self):
        """The job was shown. The window opens the steps, wherever Stop was pressed."""
        recorder = self._recorder
        if recorder is None:
            self._end_recording()
            self._come_back()
            return
        try:
            steps = recorder.stop()
            self._learned = {"id": f"{time.time():.3f}", "steps": steps_mod.clean(steps) if steps else []}
        finally:
            self._end_recording()
        self._come_back()

    @call
    def took_learned(self):
        self._learned = None

    # ------------------------------------------------------------ the small bar over everything
    def _bar(self) -> dict | None:
        """What the small bar shows now: the recording, or a question while the app itself is not in front. None: no bar."""
        rec = self._recording()
        if rec:
            return {"mode": "record", "state": rec["state"], "count": len(rec["steps"]), "last": rec["steps"][-1] if rec["steps"] else ""}
        if not self._settings["ask_on_top"] or self._in_front():
            return None
        with self._runner.lock:
            waiting = [r for r in self._runner.items.values() if r.get("ask")]
            run = next((r for r in waiting if r["id"] == self._runner.current), waiting[0] if waiting else None)
            if run is None or f"{run['id']}{run['ask']['since']}" == self._put_away:
                return None
            ask = run["ask"]
            return {"mode": "ask", "id": run["id"], "name": run["name"], "parked": run["status"] == "parked", "more": len(waiting) - 1,
                    **{k: ask.get(k) for k in ("kind", "message", "window", "copy", "wants_text", "since", "page")}}

    @call
    def bar(self):
        return {"bar": self._bar(), "theme": self._settings["theme"], "calm": self._settings["calm"]}

    @call
    def bar_size(self, width, height):
        self._size_bar(int(width), int(height))

    @call
    def bar_drag(self):
        self._drag_bar()

    @call
    def bar_close(self):
        now = self._bar()
        if now and now["mode"] == "ask":
            self._put_away = f"{now['id']}{now['since']}"
        elif now:
            return self.record_cancel()

    @call
    def open_app(self):
        self._come_back()

    @call
    def remember(self, run_id):
        """Keep the way the AI did a job. The same words then use these steps."""
        run = self._runner._get(run_id)
        if not run.get("way") or run["status"] != "done":
            raise ValueError("There is nothing to remember from this task.")
        says = run["steps"][0]["text"]
        item = learn.known_task(says, self._tasks.all()) or {}
        item.update(name=run["name"], says=says[:300], steps=steps_mod.clean(run["way"]))
        saved = self._tasks.save(item)
        run["learned"] = True
        self._runner.save(run)
        return {"task": saved}

    @staticmethod
    def _can_keep(run: dict) -> bool:
        return bool(run.get("mine")) and not run.get("kept_mine") and run["status"] == "done" and str(run.get("source", "")).startswith("task:")

    @call
    def keep_mine(self, run_id):
        """The person did a step by hand. Next time the task does it the same way."""
        run = self._runner._get(run_id)
        if not self._can_keep(run):
            raise ValueError("There is nothing to remember from this task.")
        plain = lambda s: {k: v for k, v in s.items() if k not in ("who", "after")}  # noqa: E731
        item = self._tasks.get(run["source"].removeprefix("task:"))
        if item is None:
            raise ValueError("That saved task was deleted.")
        for m in run["mine"]:
            at = next((i for i, s in enumerate(item["steps"]) if plain(s) == plain(m["instead"])), None)
            if at is not None:
                item["steps"][at : at + 1] = m["steps"]
        item["steps"] = steps_mod.clean(item["steps"])
        saved = self._tasks.save(item)
        run["kept_mine"] = True
        self._runner.save(run)
        return {"task": saved}

    @call
    def choose_file(self):
        if self._window is None:
            return {"paths": ""}
        import webview

        kind = getattr(webview, "FileDialog", None)
        chosen = self._window.create_file_dialog(kind.OPEN if kind else webview.OPEN_DIALOG, allow_multiple=True)
        return {"paths": "\n".join(chosen or [])}

    # ------------------------------------------------------------ saved tasks
    @call
    def tasks(self):
        return {"tasks": self._tasks.all(), "deleted": [{"id": t["id"], "name": t["name"]} for t in self._tasks.all(trash=True)]}

    @call
    def save_task(self, task):
        name = str(task.get("name") or "").strip()[:80]
        if not name:
            raise ValueError("Give the task a name.")
        item = (self._tasks.get(task["id"]) if task.get("id") else None) or {}
        item.update(name=name, steps=steps_mod.clean(task.get("steps")), says=str(task.get("says") or "").strip()[:300], background=bool(task.get("background")))
        if item["background"] and (why := why_not(item["steps"])):
            raise ValueError(why)
        return {"task": self._tasks.save(item)}

    @call
    def delete_task(self, task_id):
        self._tasks.delete(task_id)

    @call
    def restore_task(self, task_id):
        self._tasks.restore(task_id)

    # ------------------------------------------------------------ answers
    @call
    def models(self):
        """Model names to choose from, by website."""
        return {"models": models.known(), "efforts": list(models.EFFORTS)}

    @call
    def copy_text(self, text):
        self._runner.desk.set_clipboard(str(text))

    @call
    def export(self, run_id):
        run = self._runner._get(run_id)
        body = f"# {run['name']}\n\n{time.strftime('%d %B %Y, %H:%M', time.localtime(run['created']))}\n"
        for name in run.get("order", []):
            body += f"\n## {name}\n\n{run['saved'].get(name, '')}\n"
        safe = re.sub(r"[^\w .-]+", "", run["name"]).strip()[:50] or "Answers"
        target = None
        if self._window is not None:
            import webview

            kind = getattr(webview, "FileDialog", None)
            chosen = self._window.create_file_dialog(kind.SAVE if kind else webview.SAVE_DIALOG, save_filename=f"{safe}.md")
            if not chosen:
                return {"path": ""}
            target = Path(chosen if isinstance(chosen, str) else chosen[0])
        else:
            target = data_dir() / f"{safe}.md"
        target.write_text(body, encoding="utf-8")
        return {"path": str(target)}

    # ------------------------------------------------------------ settings
    @call
    def set(self, key, value):
        self._settings.set(key, value)
        if key == "start_with_windows":
            autostart.set_enabled(value)
        if key == "local_model" and self._engine.running_model and not self._runner.busy():
            threading.Thread(target=self._engine.stop, daemon=True).start()
        self._runner.bump()

    @call
    def save_key(self, name, value):
        keys.save(name, str(value or ""))
        if name in self._brains.online:
            self._brains.online[name].resting_until = 0

    @call
    def test_key(self, name):
        reply = self._brains.online[name].ask("Reply with one word.", "Say ready.", max_tokens=20)
        return {"seconds": round(reply.seconds, 1)}

    @call
    def open_page(self, name):
        if name in ONLINE:
            webbrowser.open(ONLINE[name]["key_page"])

    @call
    def open_folder(self, which):
        target = {"log": log_path(), "data": data_dir(), "old": old_results_dir(), "files": steps_mod.results_dir()}.get(which)
        if target is None or not target.exists():
            raise ValueError("There is nothing there yet.")
        if sys.platform == "win32":
            os.startfile(target)

    # ------------------------------------------------------------ AI on the laptop
    @call
    def download_model(self, model):
        self._engine.start_download(model)

    @call
    def stop_download(self):
        self._engine.stop_download()

    @call
    def remove_model(self, model):
        if self._runner.busy():
            raise ValueError("Wait until the tasks are finished.")
        self._engine.remove(model)

    # ------------------------------------------------------------ talking
    @call
    def voice(self, what):
        """start | finish | cancel | get (download) | stop_get | remove"""
        if what == "start":
            self._voice.start()
        elif what == "finish":
            self._voice.finish()
        elif what == "cancel":
            self._voice.cancel()
        elif what == "get":
            self._voice.get()
        elif what == "stop_get" and self._voice.download:
            self._voice.download["stop"].set()
        elif what == "remove":
            self._voice.remove()

    @call
    def check_graphics(self):
        self._engine.devices = None
        return {"graphics": self._engine.graphics()}

    @call
    def start_test(self, which):
        """which: 'local' or an online brain. Results are kept, so brains can be compared."""
        if self._test and self._test["running"]:
            raise ValueError("A test is already running.")
        if self._runner.busy():
            raise ValueError("Wait until the tasks are finished, so the speeds are fair.")
        if which != "local" and not self._settings["online_ok"]:
            raise ValueError("Turn on the online brain first.")
        brain = self._brains.local if which == "local" else self._brains.online[which]
        why = brain.ready()
        if why:
            raise ValueError(why)
        stop = threading.Event()
        self._test = {"running": True, "brain": brain.name, "done": 0, "of": len(speedtest.JOBS), "stop": stop}

        def work() -> None:
            try:
                result = speedtest.run(brain, lambda n, _rows: self._test.update(done=n), stop.is_set)
                result["graphics"] = self._engine.on_graphics if which == "local" else None
                result["key"] = self._settings["local_model"] if which == "local" else which
                results = read_json(data_dir() / "speed.json", {})
                if not stop.is_set():
                    results[result["key"]] = result
                    write_json(data_dir() / "speed.json", results)
            except Exception:
                log.exception("Speed test failed")
            finally:
                self._test["running"] = False

        threading.Thread(target=work, name="speed-test", daemon=True).start()

    @call
    def stop_test(self):
        if self._test:
            self._test["stop"].set()

    @call
    def test_results(self):
        order = [*ONLINE, *MODELS]
        results = read_json(data_dir() / "speed.json", {})
        return {"results": [results[k] for k in order if k in results]}

    # ------------------------------------------------------------ updates
    @call
    def check_update(self):
        self._look_for_update(by_hand=True)

    def _look_for_update(self, by_hand: bool = False) -> None:
        if self._update["state"] in {"downloading", "installing"}:
            return
        release = updater.check()
        self._release = release
        if release is None:
            self._update.update(state="newest" if by_hand else "", error="")
            return
        self._update.update(state="available", version=release.version, notes=release.notes[:4000], error="")

    @call
    def install_update(self):
        if self._release is None or not updater.can_install():
            raise ValueError("There is no update to install.")
        if self._runner.busy():
            raise ValueError("I update when no task is running. Your tasks go first.")
        self._update.update(state="downloading", percent=0, error="")
        threading.Thread(target=self._install, name="update", daemon=True).start()

    def _install(self) -> None:
        try:
            setup = updater.download(self._release, lambda done, total: self._update.update(percent=round(done * 100 / total) if total else 0))
            if self._runner.busy():
                self._update.update(state="available")
                return
            self._update.update(state="installing")
            updater.install(setup, background=self._hidden())
            self._quit()
        except updater.UpdateError as exc:
            self._update.update(state="available", error=str(exc))

    def _update_loop(self) -> None:
        """Looks at the start and every six hours. Installs by itself only when nothing is running, once per version."""
        while True:
            self._look_for_update()
            for _ in range(6 * 60):
                r = self._release
                if (r and self._settings["auto_update"] and updater.can_install() and self._update["state"] == "available" and not self._runner.busy()
                        and not (self._test and self._test["running"]) and self._settings["update_tried"] != r.version
                        and not (self._engine.download and not self._engine.download.get("finished"))):
                    self._settings.set("update_tried", r.version)
                    self._update.update(state="downloading", percent=0, error="")
                    self._install()
                time.sleep(60)

    def _close(self) -> None:
        if self._recorder:
            self._recorder.stop()
        self._armed, self._recorder = False, None
        self._runner.bridge.close()
        self._runner.close()
        self._voice.cancel()
        self._engine.stop_download()
        self._engine.stop()


__all__ = ["OPEN", "Api"]

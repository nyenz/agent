"""What the app's screens may ask for. Every call answers {ok, ...} or {ok: false, error: plain words}."""

from __future__ import annotations

import copy
import functools
import hashlib
import json
import logging
import os
import re
import sys
import threading
import time
import webbrowser
from pathlib import Path

from . import APP_NAME, __version__, keys, learn, speedtest, updater
from . import steps as steps_mod
from .brains import ONLINE, BrainError, Brains
from .desktop import autostart
from .local_ai import MODELS, LocalAI
from .logs import log_path
from .paths import data_dir, old_results_dir
from .runner import OPEN, Runner
from .store import Folder, Settings, read_json, write_json

log = logging.getLogger(__name__)
PLAIN = (ValueError, BrainError, updater.UpdateError, steps_mod.StepFailed)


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
        self._runner = Runner(desk, self._brains, self._settings, self._notify, watch_input, speed)
        self._tasks = Folder("tasks")
        self._tasks.empty_old()
        self._recorder: learn.Recorder | None = None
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
                     ("id", "name", "status", "at", "now", "error", "ask", "created", "ended", "source", "step_since", "learned")} 
                    | {"total": len(run["steps"]), "can_learn": bool(run.get("way")) and len(run["steps"]) == 1 and run["status"] == "done"}
                    for run in runs]
            rows = copy.deepcopy(rows)
        test = {k: v for k, v in self._test.items() if k != "stop"} if self._test else None
        return {"app": APP_NAME, "version": __version__, "revision": r.revision, "paused": r.paused, "current": r.current, "runs": rows,
                "settings": dict(self._settings.data), "local": self._engine.status(), "test": test, "update": dict(self._update),
                "online": [{"id": k, "name": v["name"], "company": v["company"], "has_key": bool(keys.load(k)),
                            "resting": max(0, round(self._brains.online[k].resting_until - time.time()))} for k, v in ONLINE.items()],
                "brain": self._brain_line(), "warning": r.input_warning, "went_back": self._went_back, "desk": self._desk() if with_desk else r._desk_seen[1],
                "recording": {"steps": [steps_mod.describe(s) for s in self._recorder.steps]} if self._recorder else None,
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
            return {"id": self._runner.add(known["name"], known["steps"], "saved"), "known": known["name"]}
        return {"id": self._runner.add(text.splitlines()[0][:80], [{"kind": "do", "text": text}], "task")}

    @call
    def start_steps(self, name, steps):
        return {"id": self._runner.add(str(name or "Task"), steps, "saved")}

    @call
    def start_chats(self, plan):
        steps = steps_mod.chat_steps(plan)
        write_json(data_dir() / "last_chats.json", plan)
        title = {"same": "Ask", "each": "Ask", "pass": "Pass along"}[plan["mode"]] + ": " + (str(plan.get("question") or "") or "a question per chat")
        return {"id": self._runner.add(re.sub(r"\s+", " ", title)[:80], steps, "chats", plan)}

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

    # ------------------------------------------------------------ learning a job
    @call
    def record(self):
        """Watch the person do a job once."""
        if self._recorder:
            raise ValueError("I am watching already.")
        if self._runner.busy():
            raise ValueError("Wait until the tasks are finished, so I only see what you do.")
        self._runner.recording = True
        try:
            self._recorder = learn.Recorder(self._runner.desk, self._runner.bump).start()
        except Exception:
            self._runner.recording = False
            raise
        if self._recorder.error:
            log.error("Recording failed: %s", self._recorder.error)
            self._recorder.stop()
            self._recorder, self._runner.recording = None, False
            raise ValueError("Windows did not let me watch the mouse and keyboard. Close the app fully, open it again and try once more.")

    @call
    def stop_record(self):
        recorder, self._recorder = self._recorder, None
        if recorder is None:
            raise ValueError("I was not watching.")
        try:
            steps = recorder.stop()
        finally:
            self._runner.recording = False
            self._runner.wake.set()
            self._runner.bump()
        return {"steps": steps_mod.clean(steps) if steps else []}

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
        item.update(name=name, steps=steps_mod.clean(task.get("steps")), says=str(task.get("says") or "").strip()[:300])
        return {"task": self._tasks.save(item)}

    @call
    def delete_task(self, task_id):
        self._tasks.delete(task_id)

    @call
    def restore_task(self, task_id):
        self._tasks.restore(task_id)

    # ------------------------------------------------------------ answers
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
        target = {"log": log_path(), "data": data_dir(), "old": old_results_dir()}.get(which)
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
        self._runner.close()
        self._engine.stop_download()
        self._engine.stop()


__all__ = ["OPEN", "Api"]

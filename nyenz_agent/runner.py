"""The worker: one task at a time, saved after every step, so a power cut never loses the place."""

from __future__ import annotations

import copy
import logging
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager

from . import care, learn
from . import steps as steps_mod
from .accounts import SITES, Accounts, reset_time
from .background import BackgroundDesk, Bridge, why_not
from .brains import BrainError, Brains
from .desktop.base import DesktopError, StopRun
from .freefall.act.interrupt import UserInputMonitor
from .freefall.safety.killswitch import KillSwitch
from .reading import same_answer
from .store import Folder, Settings

log = logging.getLogger(__name__)
OPEN = {"queued", "running", "needs_you", "parked", "sleeping"}
TOGETHER = 3  # tasks that may be open at once; only one of them ever has the mouse and keyboard
IDLE_AFTER = 1.5  # seconds without the person touching the mouse or keyboard before the agent goes on


def clock(at: float) -> str:
    """3:40 PM, or Mon 3:40 PM when it is not today."""
    same = time.localtime(at)[:3] == time.localtime()[:3]
    return time.strftime("%I:%M %p" if same else "%a %I:%M %p", time.localtime(at)).replace(" 0", " ").removeprefix("0")


class Parked(Exception):
    """The task waits for the person while the next one runs."""


class Sleeping(Exception):
    """The task goes on at a later moment: an account is used up until then."""


class Ctx:
    """What a step may use."""

    def __init__(self, runner: Runner, run: dict) -> None:
        self.runner, self.run = runner, run
        self.brains, self.settings = runner.brains, runner.settings
        self.background = bool(run.get("background"))  # in its own web pages: needs no screen, mouse or keyboard
        self.desk = runner.desks.setdefault(run["id"], BackgroundDesk(runner.bridge)) if self.background else runner.desk
        self.shown = False  # its page was brought to the person
        self.accounts = runner.accounts
        self.stop = threading.Event()
        self.answer: str | None = None
        self.front = 0  # the window this task last had in front
        self.has, self.wants = False, False  # the screen: only one task has it
        self.windows = runner.kept.setdefault(run["id"], {})  # a task that waited finds its own windows again

    @property
    def saved(self) -> dict[str, str]:
        return self.run.setdefault("saved", {})

    def patience(self, seconds: float) -> float:
        return seconds * self.runner.speed

    def sleep(self, seconds: float) -> None:
        end = time.monotonic() + seconds * self.runner.speed
        while True:
            self.check()
            left = end - time.monotonic()
            if left <= 0:
                return
            time.sleep(min(0.1, left))

    def check(self) -> None:
        """Stops, pauses and a locked laptop are noticed here, between any two actions."""
        r = self.runner
        told = ""
        while True:
            if r.stop_flag.is_set() or self.stop.is_set():
                raise StopRun
            why = "Paused" if r.paused else "The laptop is locked. I go on when you unlock it" if not self.background and r.is_locked() else ""
            if not why:
                break
            if why != told:
                self.status(why)
                told = why
            time.sleep(0.1)
        if told:
            self.status("Working")

    def hold_for_person(self) -> None:
        """Never fight over the mouse: while the person is using it, wait."""
        self.check()
        if self.background:
            return
        told, called, began = False, False, time.monotonic()
        while (idle := self.runner.person_idle()) < IDLE_AFTER:
            if not told:
                self.status("You are using the mouse or keyboard. I go on when you stop")
                told = True
            if not called and time.monotonic() - began > 20:
                called = True
                self.runner.notify("I need the mouse for a moment", f"{self.run['name']} waits until you let go of the mouse and keyboard.")
            time.sleep(min(0.2, IDLE_AFTER - idle))
            self.check()
        if told:
            self.status("Working")

    def person_here(self) -> bool:
        return not self.background and self.runner.person_idle() < IDLE_AFTER

    @contextmanager
    def away(self):
        """While this task only waits, another one may use the screen. Nothing may be clicked or typed in here."""
        if self.background:
            yield
            return
        self.runner.let_go(self)
        try:
            yield
        finally:
            self.runner.take(self)

    def log(self, text: str, tone: str = "") -> None:
        with self.runner.lock:
            lines = self.run.setdefault("log", [])
            lines.append({"t": time.time(), "text": text[:400], "tone": tone, "step": self.run.get("at", 0)})
            del lines[:-400]
        self.runner.bump()

    def status(self, text: str) -> None:
        with self.runner.lock:
            self.run["now"] = text
        self.runner.bump()

    def took(self, brain: str, seconds: float) -> None:
        with self.runner.lock:
            self.run["brain"], self.run["brain_seconds"] = brain, round(seconds, 1)
        self.log(f"{brain} thought for {seconds:.1f} seconds", "quiet")

    def save(self) -> None:
        self.runner.save(self.run)

    def commit(self) -> None:
        """Just before something that must not happen twice (sending)."""
        self.run["committed"] = True
        self.save()

    def save_text(self, name: str, text: str, show: bool = True) -> None:
        with self.runner.lock:
            self.saved[name] = text
            if show:
                self.run.setdefault("order", [])
                if name not in self.run["order"]:
                    self.run["order"].append(name)
        self.save()
        if show:
            self.log(f"Saved: {name}", "good")

    def approve(self, what: str, window: str) -> bool:
        """Ask before sending, deleting, paying and the like. An answer given while parked counts once."""
        given = self.run.get("granted", {})
        if what in given:
            yes = given.pop(what)
            self.save()
            return yes
        answer = self.need_person("approve", what, window=window)
        return answer == "yes"

    def need_person(self, kind: str, message: str, solved: Callable[[], bool] | None = None, wants_text: bool = False, window: str = "",
                    copy: str = "") -> str:
        """Call the person and wait. Goes on by itself when `solved()` turns true, or when they answer in the app."""
        r = self.runner
        with r.lock:
            self.run["status"] = "needs_you"
            self.run["ask"] = {"kind": kind, "message": message, "wants_text": wants_text, "window": window, "copy": copy, "since": time.time(),
                               "page": self.background and bool(self.windows)}  # there is a page to show
            self.answer = None
        self.log(message, "ask")
        self.save()
        r.notify("Nyenz Automation Agent needs you", message)
        try:
            answer = self._wait_for_person(solved)
        except Parked:
            raise  # the question stays open in the app
        except BaseException:
            self._answered()
            raise
        self._answered()
        return answer

    def _answered(self) -> None:
        with self.runner.lock:
            self.run["ask"], self.run["status"] = None, "running"
        self.save()
        if self.shown:
            self.shown = False
            try:
                self.desk.hide()
            except DesktopError:
                log.info("The page could not be put away")

    def _wait_for_person(self, solved: Callable[[], bool] | None) -> str:
        r, checked = self.runner, time.monotonic()
        while True:
            if r.stop_flag.is_set() or self.stop.is_set():
                raise StopRun
            if self.answer is not None:
                answer, self.answer = self.answer, None
                self.log("You answered. Going on", "good")
                return answer
            if solved and time.monotonic() - checked > 1.5 * r.speed:
                checked = time.monotonic()
                if (self.background or not r.is_locked()) and solved():
                    self.log("Solved. Going on by myself", "good")
                    return ""
            if time.time() - self.run["ask"]["since"] > self.settings["park_minutes"] * 60 * r.speed and r.others_waiting(self.run["id"]):
                raise Parked
            time.sleep(0.1)


class Runner:
    def __init__(self, desk, brains: Brains, settings: Settings, notify: Callable[[str, str], None] = lambda _a, _b: None, watch_input: bool = True,
                 speed: float = 1.0) -> None:
        self.desk, self.brains, self.settings, self.notify = desk, brains, settings, notify
        self.speed = speed  # below 1 only in tests
        self.runs = Folder("runs")
        self.accounts = Accounts()
        self.bridge = Bridge(desk)
        self.desks: dict[str, BackgroundDesk] = {}  # the pages of open background tasks
        self.lock = threading.RLock()
        self.items: dict[str, dict] = {}
        self.stop_flag = threading.Event()  # everything stops: the app closes
        self.jobs: dict[str, Ctx] = {}  # the open tasks, each in its own thread
        self.screen = threading.Lock()  # who has it may use the mouse and keyboard
        self.turns = 0  # how often the screen went to another task
        self._had = ""
        self.wake = threading.Event()
        self.closing = False
        self.paused = False
        self.recording = False  # the person is showing a job: nothing else may use the screen
        self.current = ""  # the task that has the screen
        self.revision = 0
        self.kept: dict[str, dict[str, int]] = {}  # the windows of open tasks
        self.watch_input = watch_input
        self.can_watch = False  # tests switch it on
        self.monitor: UserInputMonitor | None = None
        self.input_warning = ""
        self._lock_seen = (0.0, False)
        self.names: dict[str, int] = {}  # the running task's own names for its windows
        self._desk_seen: tuple[float, dict] = (0.0, {"screen": [16, 9], "windows": []})
        self._load()
        self.thread = threading.Thread(target=self._work, name="runner", daemon=True)

    # ------------------------------------------------------------ starting up
    def _load(self) -> None:
        self.runs.empty_old()
        for run in self.runs.all():
            self.items[run["id"]] = run
            if run.get("status") in {"running", "needs_you"}:
                if run.get("committed"):
                    run["status"] = "parked"
                    run["ask"] = {"kind": "cut_off", "message": "The laptop went off just after I pressed Send. Did it arrive? Continue goes to the next step. "
                                  "Do it again sends once more.", "wants_text": False, "window": "", "copy": "", "since": time.time()}
                else:
                    run["status"], run["ask"] = "queued", None
                    run.setdefault("log", []).append({"t": time.time(), "text": "The app was closed or the laptop went off. Going on from the same step.", "tone": "warn",
                                                      "step": run.get("at", 0)})
                self.runs.save(run)

    def start(self) -> None:
        self.thread.start()

    def bump(self) -> None:
        self.revision += 1

    def save(self, run: dict) -> None:
        with self.lock:
            self.runs.save(copy.deepcopy(run))
        self.bump()

    # ------------------------------------------------------------ what the app calls
    def add(self, name: str, steps: list[dict], source: str = "", plan: dict | None = None, background: bool = False) -> str:
        if background and (why := why_not(steps_mod.clean(steps))):
            raise ValueError(why)
        run = {"name": name[:80] or "Task", "steps": steps_mod.clean(steps), "at": 0, "status": "queued", "log": [], "saved": {}, "order": [], "source": source,
               "plan": plan, "ask": None, "now": "", "error": "", "background": background}
        self.runs.save(run)
        with self.lock:
            self.items[run["id"]] = run
        self.bump()
        self.wake.set()
        return run["id"]

    def _get(self, run_id: str) -> dict:
        run = self.items.get(run_id)
        if run is None:
            raise ValueError("That task is no longer in the list.")
        return run

    def reply(self, run_id: str, answer: str) -> None:
        """Continue / yes / no / typed text / again (repeat the step) / skip."""
        with self.lock:
            run = self._get(run_id)
            ask = run.get("ask")
            if not ask:
                return
            if run_id in self.jobs and run["status"] == "needs_you":
                if answer == "skip" and ask["kind"] not in {"stuck", "yours"}:
                    raise ValueError("Stop the task instead, or do the step yourself and press Continue.")
                self.jobs[run_id].answer = answer
                return
            if run["status"] != "parked":
                return
            if ask["kind"] == "approve":
                run.setdefault("granted", {})[ask["message"]] = answer == "yes"
            elif ask["kind"] == "question" and answer:
                run.setdefault("ai_history", []).append(f"- the user answered: {answer[:500]}")
            elif ask["kind"] in {"stuck", "yours"}:
                run["told"] = answer or "done"
            elif ask["kind"] in {"cut_off", "me"} and answer != "again":
                run["at"] += 1
            run["committed"] = False
            run["ask"], run["status"], run["first"] = None, "queued", True
            self.save(run)
        self.wake.set()

    def show_page(self, run_id: str) -> None:
        """Bring the page of a background task to the person, who answers there."""
        ctx = self.jobs.get(run_id)
        if ctx is None or not ctx.background:
            raise ValueError("There is no page to show any more.")
        try:
            ctx.desk.show()
            ctx.shown = True
        except DesktopError as exc:
            raise ValueError(str(exc)) from exc

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        self.bump()
        self.wake.set()

    def stop(self, run_id: str) -> None:
        with self.lock:
            run = self._get(run_id)
            if run_id in self.jobs:
                self.jobs[run_id].stop.set()
            elif run["status"] in OPEN:
                run["status"], run["ask"], run["now"] = "stopped", None, ""
                self.save(run)

    def again(self, run_id: str, from_start: bool) -> None:
        """Try a stopped or failed task again, from the step it was at or from the beginning."""
        with self.lock:
            run = self._get(run_id)
            if run["status"] in OPEN:
                raise ValueError("This task is still running.")
            if from_start or run["at"] >= len(run["steps"]):
                run["at"], run["saved"], run["order"], run["sent"], run["ai_history"] = 0, {}, [], {}, []
            run.update(status="queued", error="", ask=None, committed=False, now="")
            self.save(run)
        self.wake.set()

    def delete(self, run_id: str) -> None:
        with self.lock:
            run = self._get(run_id)
            if run["status"] in OPEN:
                raise ValueError("Stop the task before you delete it.")
            self.runs.delete(run_id)
            del self.items[run_id]
        self.bump()

    def restore(self, run_id: str) -> None:
        self.runs.restore(run_id)
        run = self.runs.get(run_id)
        if run:
            self.items[run_id] = run
        self.bump()

    def busy(self) -> bool:
        with self.lock:
            return any(r["status"] in {"queued", "running", "needs_you"} for r in self.items.values())

    def others_waiting(self, run_id: str) -> bool:
        with self.lock:
            return any(r["status"] == "queued" for key, r in self.items.items() if key != run_id) or any(job.wants for job in list(self.jobs.values()))

    # ------------------------------------------------------------ the person and the computer
    def is_locked(self) -> bool:
        when, value = self._lock_seen
        if time.monotonic() - when > 1:
            value = self.desk.locked()
            self._lock_seen = (time.monotonic(), value)
        return value

    def desk_view(self) -> dict:
        """The screen in small, for the Desk page: which windows are open, where, and which one is in front."""
        when, view = self._desk_seen
        if time.monotonic() - when > 0.6:
            left, top, width, height = self.desk.work_area()
            names = {hwnd: name for name, hwnd in list(self.names.items())} if self.current else {}
            front = self.desk.foreground()
            rows = []
            for w in self.desk.windows():
                x, y = max(0, w.x - left), max(0, w.y - top)
                w_seen, h_seen = min(width, w.x - left + w.w) - x, min(height, w.y - top + w.h) - y
                if w.minimized or w_seen < 40 or h_seen < 30:
                    continue
                rows.append({"name": names.get(w.hwnd, ""), "title": w.title[:80], "app": w.exe.removesuffix(".exe"), "x": x / width, "y": y / height,
                             "w": w_seen / width, "h": h_seen / height, "front": bool(front and front.hwnd == w.hwnd)})
            view = {"screen": [width, height], "windows": rows[:10]}
            self._desk_seen = (time.monotonic(), view)
        return view

    def person_idle(self) -> float:
        return self.monitor.idle_for() if self.monitor else float("inf")

    def _watch(self) -> None:
        if not self.watch_input:
            return
        self.monitor = UserInputMonitor(KillSwitch(), on_kill=self._stop_all).start()
        self.input_warning = ""
        if self.monitor.error:
            log.error("Input watching failed: %s", self.monitor.error)
            self.input_warning = "Esc twice can't be watched right now. Use the Stop button in this window."

    def _unwatch(self) -> None:
        if self.monitor:
            self.monitor.stop()
            self.monitor = None

    def _stop_all(self) -> None:
        for job in list(self.jobs.values()):
            job.stop.set()

    # ------------------------------------------------------------ sharing the screen
    def take(self, ctx: Ctx) -> None:
        """Wait for the screen. When another task had it meanwhile, this task's own window comes back to the front."""
        ctx.wants, told = True, False
        try:
            while not self.screen.acquire(timeout=0.2):
                if ctx.stop.is_set() or self.stop_flag.is_set():
                    raise StopRun
                if not told:
                    ctx.status("Waiting for the other task to finish its step")
                    told = True
        finally:
            ctx.wants = False
        changed = self._got(ctx)
        self.bump()
        if changed and ctx.front and self.desk.window(ctx.front):
            self.desk.focus(ctx.front)

    def _got(self, ctx: Ctx) -> bool:
        """This task has the screen now. True when another one had it before."""
        with self.lock:
            changed, self._had = self._had not in ("", ctx.run["id"]), ctx.run["id"]
            self.turns += changed
            ctx.has, self.current, self.names = True, ctx.run["id"], ctx.windows
        return changed

    def let_go(self, ctx: Ctx) -> None:
        front = self.desk.foreground()
        ctx.front = front.hwnd if front else ctx.front
        ctx.has = False
        self.screen.release()
        self.wake.set()

    # ------------------------------------------------------------ the work
    def _next(self, background: bool = False) -> dict | None:
        with self.lock:
            queued = [r for r in self.items.values() if bool(r.get("background")) == background
                      and (r["status"] == "queued" or (r["status"] == "sleeping" and r.get("wake_at", 0) <= time.time()))]
            return min(queued, key=lambda r: (not r.get("first"), r["created"])) if queued else None

    def _open(self, background: bool) -> int:
        return sum(job.background == background for job in list(self.jobs.values()))

    def _may_start(self) -> bool:
        if self.paused or self.recording or self.closing:
            return False
        open_now = self._open(False)
        return not open_now or (bool(self.settings["side_by_side"]) and open_now < TOGETHER and not self.screen.locked())

    def _start_background(self) -> bool:
        """A task in its own web pages needs nothing that others use, so it starts beside them, also while a job is shown."""
        run = None if self.paused or self.closing or self._open(True) >= TOGETHER else self._next(background=True)
        if run is None:
            return False
        ctx = Ctx(self, run)
        with self.lock:
            self.jobs[run["id"]] = ctx
            run["status"] = "running"
            self.current = self.current or run["id"]
            self.bridge.running += 1
        threading.Thread(target=self._job, args=(ctx,), name=f"task-{run['id']}", daemon=True).start()
        return True

    def _work(self) -> None:
        """Hands out the tasks. A second one starts only while every open one is just waiting."""
        while not self.closing:
            if self._start_background():
                continue
            run = self._next() if self._may_start() else None
            if run is None or not self.screen.acquire(blocking=False):
                self.wake.wait(0.5)
                self.wake.clear()
                continue
            ctx = Ctx(self, run)
            with self.lock:
                first = not self._open(False)
                self.jobs[run["id"]] = ctx
                run["status"] = "running"
                self._got(ctx)
            if first:
                self._watch()
            threading.Thread(target=self._job, args=(ctx,), name=f"task-{run['id']}", daemon=True).start()

    def _job(self, ctx: Ctx) -> None:
        run = ctx.run
        try:
            self._one(ctx)
        except Exception:
            log.exception("A task ended unexpectedly")
            run["status"], run["error"], run["ask"] = "failed", "Something unexpected went wrong. The details are in the log (Settings, Open log).", None
            self.save(run)
        finally:
            try:
                self.desk.keep_awake(False)
            except Exception:
                log.exception("keep_awake")
            with self.lock:
                self.jobs.pop(run["id"], None)
                last = not self._open(False)
                self.bridge.running -= ctx.background
                if self.current == run["id"]:
                    self.current = next(iter(self.jobs), "")
            if last and not ctx.background:
                self._unwatch()
            if ctx.has:
                self.screen.release()
            self.bump()
            self.wake.set()

    def _one(self, ctx: Ctx) -> None:
        run = ctx.run
        run.update(status="running", error="", now="Working", first=False)
        self.save(run)
        if self.settings["keep_awake"]:
            self.desk.keep_awake(True)
        try:
            while run["at"] < len(run["steps"]):
                step = run["steps"][run["at"]]
                if step.get("after", 0) > time.time():
                    run["wake_at"] = step["after"]
                    raise Sleeping
                ctx.log(steps_mod.describe(step), "step")
                run["step_since"] = time.time()
                ctx.status("Working")
                ctx.check()
                self._step(ctx, step)
                run["at"] += 1
                run["committed"] = False
                self.save(run)
            run["status"], run["now"] = "done", ""
            ctx.log("Finished", "good")
            self.notify("Finished", run["name"])
        except StopRun:
            run["status"], run["now"], run["ask"] = "stopped", "", None
            ctx.log("Stopped", "warn")
        except Sleeping:
            run["status"], run["now"] = "sleeping", ""
            ctx.log(f"I go on by myself at about {clock(run['wake_at'])}", "warn")
        except Parked:
            run["status"], run["now"] = "parked", ""
            ctx.log("Still waiting for you. I do the next task meanwhile", "warn")
        except (steps_mod.StepFailed, BrainError, DesktopError) as exc:
            run["status"], run["error"], run["now"], run["ask"] = "failed", str(exc), "", None
            ctx.log(str(exc), "bad")
            self.notify("A task stopped", str(exc))
        run["ended"] = time.time()
        if run["status"] not in OPEN:
            self.kept.pop(run["id"], None)
            self._tidy_pages(run)
        self.save(run)

    def _tidy_pages(self, run: dict) -> None:
        """The pages of a finished background task are closed. After a problem they stay, so the person can look."""
        desk = self.desks.pop(run["id"], None)
        if desk and run["status"] == "done":
            try:
                desk.close_all()
            except DesktopError:
                log.info("The task's pages were closed already")

    def _step(self, ctx: Ctx, step: dict) -> None:
        """One step: by the agent, by the person, or skipped. A problem is never the end: clear it, look, then ask."""
        run, job = ctx.run, steps_mod.describe(step)
        told, cleared = run.pop("told", ""), False
        if step.get("who") == "skip":
            ctx.log("Skipped", "warn")
            return
        if step.get("who") == "me" and not told:
            extra = " Copy the text with Ctrl+C, then press I did it." if step["kind"] in {"read", "copy"} else ""
            told = self._watched(ctx, step, "yours", f"You do this one: {job}.{extra}")
        while True:
            try:
                if told == "skip":
                    ctx.log("Skipped", "warn")
                    return
                if told == "done":
                    steps_mod.by_person(ctx, step)
                    ctx.log("You did this step", "good")
                    return
                steps_mod.do(ctx, step)
                return
            except steps_mod.LimitReached as exc:
                if self._wait_for_limit(ctx, exc):
                    return
                problem = str(exc) + " It doesn't say when it is ready again. You can set a timer on the Accounts page."
                cleared = True
            except (steps_mod.StepFailed, BrainError, DesktopError) as exc:
                problem = str(exc)
            ctx.log(problem, "bad")
            run.pop("seen", None)
            if not cleared and told != "done" and not run.get("committed"):
                cleared = True
                if care.get_past(ctx, step, job, problem):
                    ctx.log("Trying this step once more")
                    continue
            sent = " My question may have been sent already, so look before you choose Try again." if run.get("committed") else ""
            seen = f" What I see: {run['seen']}" if run.get("seen") else ""
            told = self._watched(ctx, step, "stuck", problem + sent + seen)
            run["committed"], cleared = False, False

    def _watched(self, ctx: Ctx, step: dict, kind: str, message: str) -> str:
        """Ask the person, and look how they do it, so it can be kept for next time."""
        watcher = None
        if (self.watch_input or self.can_watch) and not ctx.background:
            watcher, front = learn.Recorder(self.desk), self.desk.foreground()
            known = {hwnd: label for label, hwnd in ctx.windows.items()}
            if front:
                known.setdefault(front.hwnd, "")
            watcher.know(known)
            watcher.start()
        try:
            told = ctx.need_person(kind, message) or "done"
        finally:
            steps = watcher.stop() if watcher else []
        if told == "done" and steps:
            self._keep_how(ctx, step, steps)
        return told

    def _keep_how(self, ctx: Ctx, step: dict, steps: list[dict]) -> None:
        try:
            steps = steps_mod.clean(steps)
            words = steps_mod.fill(step.get("text", ""), ctx.saved)
        except (ValueError, steps_mod.StepFailed):
            log.info("What the person did could not be written as steps")
            return
        for s in steps:  # typed what the step says, so next time it follows the step's own text again
            if words and s.get("text") and same_answer(s["text"], words):
                s["text"] = step["text"]
        if step["kind"] == "do" and len(ctx.run["steps"]) == 1:
            ctx.run["way"] = [*ctx.run.get("way", []), *steps]  # the AI's part and the person's part: "Remember this way" keeps both
        else:
            ctx.run.setdefault("mine", []).append({"instead": step, "steps": steps})

    def _wait_for_limit(self, ctx: Ctx, exc: steps_mod.LimitReached) -> bool:
        """The site says when this account can go on: do the rest of the task first, then ask again at that time."""
        run, at = ctx.run, ctx.run["at"]
        a = self.account_of(run, exc.window)
        until = 0.0
        if a:
            a = self.accounts.used_up(a["id"], exc.said)
            until = a["ready_at"]
        until = until or reset_time(exc.said) or 0.0
        if until <= time.time() or until - time.time() > 8 * 86400:
            return False
        until += 60  # a minute later, so a clock that is a little off doesn't matter
        asked = next((i for i in range(at, -1, -1) if run["steps"][i]["kind"] == "send" and run["steps"][i].get("window") == exc.window), None)
        if asked is None:
            return False
        with self.lock:
            read, rest = run["steps"][at], run["steps"][at + 1:]
            name = "{{" + (read.get("save") or exc.window) + "}}"
            again = [dict(run["steps"][asked]) | {"after": until}, {k: v for k, v in read.items() if k != "after"}]
            needed = any(name in str(s.get("text", "")) or s.get("window") == exc.window for s in rest)
            run["steps"] = run["steps"][: at + 1] + (again + rest if needed or not rest else rest + again)
            run["committed"] = False
        ctx.log(f"{exc} I ask again at about {clock(until)}", "warn")
        self.notify(f"{a['name'] if a else exc.window} is used up", f"Ready again at about {clock(until)}. The task goes on by itself then.")
        return True

    def account_of(self, run: dict, label: str) -> dict | None:
        """The saved account behind a window of this task: chosen in the step, or the only one for that site and profile."""
        step = next((s for s in run["steps"] if s["kind"] in {"open", "signin"} and s.get("window") == label), {})
        if step.get("account"):
            return self.accounts.get(step["account"])
        fits = [a for a in self.accounts.all() if step.get("what") and a.get("profile", "") == step.get("profile", "")
                and (SITES[a["site"]]["url"] or a.get("url") or "?").split("//")[-1].split("/")[0] == step["what"].split("//")[-1].split("/")[0]]
        return fits[0] if len(fits) == 1 else next((a for a in fits if a.get("signed_in")), None)

    def wake_now(self, run_id: str) -> None:
        """Don't wait any longer: try again now."""
        with self.lock:
            run = self._get(run_id)
            if run["status"] != "sleeping":
                return
            run["steps"][run["at"]].pop("after", None)
            run.update(status="queued", first=True)
            self.save(run)
        self.wake.set()

    def step_by(self, run_id: str, index: int, who: str) -> None:
        """Before a step starts: who does it. 'agent', 'me' or 'skip'."""
        with self.lock:
            run = self._get(run_id)
            if not 0 <= index < len(run["steps"]) or index < run["at"] or (index == run["at"] and run["status"] in {"running", "needs_you"}):
                raise ValueError("This step has started already.")
            run["steps"][index].pop("who", None)
            if who in {"me", "skip"}:
                run["steps"][index]["who"] = who
            self.save(run)

    def close(self) -> None:
        """The app is closing. A running task keeps its place and goes on next time."""
        self.closing = True
        open_now = [(ctx, copy.deepcopy(ctx.run)) for ctx in list(self.jobs.values())]
        self.stop_flag.set()
        self.wake.set()
        for ctx, keep in open_now:
            end = time.monotonic() + 4
            while ctx.run["id"] in self.jobs and time.monotonic() < end:
                time.sleep(0.05)
            self.runs.save(keep)

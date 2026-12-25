"""What the laptop is busy with, in plain words: processor, memory, graphics, disk, and the programs, heaviest first. Only looks."""

from __future__ import annotations

import logging
import os
import shutil
import sys
import threading
import time
from pathlib import Path

import psutil

from .paths import data_dir, models_dir

log = logging.getLogger(__name__)
NAMES = {"brave": "Brave", "chrome": "Google Chrome", "msedge": "Microsoft Edge", "firefox": "Firefox", "explorer": "Windows (files and taskbar)", "code": "VS Code",
         "msmpeng": "Windows Security", "searchhost": "Windows Search", "searchindexer": "Windows Search", "dwm": "Windows (drawing the screen)", "whatsapp": "WhatsApp",
         "teams": "Teams", "ms-teams": "Teams", "winword": "Word", "excel": "Excel", "powerpnt": "PowerPoint", "capcut": "CapCut", "ffmpeg": "Video rendering (ffmpeg)",
         "node": "Node", "java": "Java", "python": "Python", "pythonw": "Python"}
WINDOWS_PARTS = {"system", "registry", "svchost", "csrss", "smss", "wininit", "services", "lsass", "winlogon", "fontdrvhost", "memory compression", "secure system",
                 "runtimebroker", "sihost", "taskhostw", "ctfmon", "conhost", "dllhost", "wmiprvse", "spoolsv", "audiodg", "startmenuexperiencehost",
                 "shellexperiencehost", "textinputhost", "applicationframehost", "securityhealthservice", "searchprotocolhost", "searchfilterhost", "backgroundtaskhost"}


class Graphics:
    """How busy the graphics chip is, from Windows' own counters. None where Windows has none."""

    def __init__(self) -> None:
        self.query = self.counter = None
        if sys.platform != "win32":
            return
        import ctypes
        from ctypes import wintypes

        try:
            self.pdh = ctypes.WinDLL("pdh")
            query, counter = wintypes.HANDLE(), wintypes.HANDLE()
            if self.pdh.PdhOpenQueryW(None, None, ctypes.byref(query)):
                return
            if self.pdh.PdhAddEnglishCounterW(query, r"\GPU Engine(*)\Utilization Percentage", None, ctypes.byref(counter)):
                return
            self.query, self.counter = query, counter
            self.pdh.PdhCollectQueryData(query)
        except OSError:
            log.info("No graphics counters here")

    def percent(self) -> float | None:
        if not self.query:
            return None
        import ctypes
        from ctypes import wintypes

        class Value(ctypes.Structure):
            _fields_ = [("status", wintypes.DWORD), ("value", ctypes.c_double)]

        class Item(ctypes.Structure):
            _fields_ = [("name", wintypes.LPWSTR), ("value", Value)]

        self.pdh.PdhCollectQueryData(self.query)
        size, count = wintypes.DWORD(0), wintypes.DWORD(0)
        self.pdh.PdhGetFormattedCounterArrayW(self.counter, 0x200, ctypes.byref(size), ctypes.byref(count), None)
        if not size.value:
            return None
        room = ctypes.create_string_buffer(size.value)
        if self.pdh.PdhGetFormattedCounterArrayW(self.counter, 0x200, ctypes.byref(size), ctypes.byref(count), room):
            return None
        kinds: dict[str, float] = {}
        for item in ctypes.cast(room, ctypes.POINTER(Item))[: count.value]:  # one line per program and kind of work; the busiest kind counts
            if item.value.status in (0, 1):
                kind = (item.name or "").rsplit("engtype_", 1)[-1]
                kinds[kind] = kinds.get(kind, 0.0) + item.value.value
        return min(100.0, max(kinds.values())) if kinds else None


def friendly(exe: str) -> str:
    stem = exe.lower().removesuffix(".exe")
    if stem in WINDOWS_PARTS:
        return "Windows itself"
    return NAMES.get(stem) or exe.removesuffix(".exe").removesuffix(".EXE") or "Unknown"


class Laptop:
    def __init__(self) -> None:
        self._procs: dict[int, psutil.Process] = {}
        self._graphics: Graphics | None = None
        self._lock = threading.Lock()
        self._quick = (0.0, 0.0)  # when, memory in percent
        psutil.cpu_percent()

    def memory_percent(self) -> float:
        """Cheap enough for every look; read again after 5 seconds."""
        if time.monotonic() - self._quick[0] > 5:
            self._quick = (time.monotonic(), psutil.virtual_memory().percent)
        return self._quick[1]

    def look(self) -> dict:
        with self._lock:
            if self._graphics is None:
                self._graphics = Graphics()
            cores = psutil.cpu_count() or 1
            mine = self._family()
            groups: dict[str, dict] = {}
            alive = {}
            for p in psutil.process_iter(["name"]):
                p = self._procs.get(p.pid, p)
                alive[p.pid] = p
                try:
                    if p.pid == 0:
                        continue
                    with p.oneshot():
                        name, cpu, memory = p.name(), p.cpu_percent() / cores, p.memory_info()
                    used = getattr(memory, "private", None) or memory.rss
                except (psutil.Error, OSError):
                    continue
                label = "The AI brain" if name.lower().startswith(("llama-server", "whisper")) else "This app" if p.pid in mine else friendly(name)
                g = groups.setdefault(label, {"name": label, "cpu": 0.0, "memory": 0, "count": 0, "mine": label in {"The AI brain", "This app"}})
                g["cpu"] += cpu
                g["memory"] += used
                g["count"] += 1
            self._procs = alive
            ram, disk = psutil.virtual_memory(), shutil.disk_usage(data_dir())
            rows = sorted(groups.values(), key=lambda g: g["cpu"] / 100 + g["memory"] / ram.total, reverse=True)[:14]
            for g in rows:
                g["cpu"] = round(g["cpu"], 1)
            graphics = self._graphics.percent()
            now = {"cpu": round(psutil.cpu_percent()), "memory": round(ram.percent), "memory_used": ram.total - ram.available, "memory_total": ram.total,
                   "graphics": None if graphics is None else round(graphics), "disk": round(disk.used * 100 / disk.total), "disk_free": disk.free, "programs": rows}
            return now | verdict(now)

    @staticmethod
    def _family() -> set[int]:
        try:
            me = psutil.Process(os.getpid())
            own = {me.name().lower(), "msedgewebview2.exe"}  # a browser it opened for a task is not the app itself
            return {me.pid, *(c.pid for c in me.children(recursive=True) if c.name().lower() in own)}
        except psutil.Error:
            return {os.getpid()}


def verdict(now: dict) -> dict:
    """One sentence: is there room, and what takes it."""
    rows = now["programs"]
    big = max(rows, key=lambda g: g["memory"], default=None)
    busy = max(rows, key=lambda g: g["cpu"], default=None)
    gb = lambda n: f"{n / 1e9:.1f} GB"  # noqa: E731
    if now["memory"] >= 90:
        return {"tone": "bad", "word": "Full", "why": f"The memory is almost full, so everything gets slow. {big['name']} takes the most, {gb(big['memory'])}. Close something first."}  # noqa: E501
    if now["cpu"] >= 90:
        return {"tone": "bad", "word": "Very busy", "why": f"The processor is at its limit. {busy['name']} works the hardest. Tasks will be slow until it is done."}
    if now["disk_free"] < 10e9:
        return {"tone": "bad", "word": "Disk almost full", "why": f"Only {gb(now['disk_free'])} is free. Windows gets slow when the disk is full."}
    if now["memory"] >= 78:
        return {"tone": "wait", "word": "Getting full", "why": f"{big['name']} takes the most memory, {gb(big['memory'])}. A big task may be slow."}
    if now["cpu"] >= 70 or (now["graphics"] or 0) >= 85:
        what = f"{busy['name']} is working hard" if now["cpu"] >= 70 else "The graphics chip is busy, so the AI brain is slower"
        return {"tone": "wait", "word": "Busy", "why": f"{what}. Tasks may be a little slower."}
    return {"tone": "good", "word": "Fine", "why": "There is plenty of room for tasks."}


def _size(folder: Path) -> int:
    total = 0
    for path in folder.rglob("*") if folder.is_dir() else []:
        try:
            total += path.stat().st_size if path.is_file() else 0
        except OSError:
            continue
    return total


def space() -> list[dict]:
    """What this app takes on the disk."""
    data, logs = data_dir(), data_dir() / "logs"
    app = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
    models = _size(models_dir())
    inside = models_dir().is_relative_to(data)
    return [{"id": "app", "name": "The app itself", "size": _size(app)}, {"id": "models", "name": "AI brains", "size": models},
            {"id": "data", "name": "Tasks and answers", "size": max(0, _size(data) - _size(logs) - (models if inside else 0))}, {"id": "logs", "name": "Log for finding problems", "size": _size(logs)}]  # noqa: E501

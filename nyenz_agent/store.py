"""Everything saved to disk. Files are written whole or not at all, and a damaged file is set aside, never deleted."""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .paths import data_dir

log = logging.getLogger(__name__)
_LOCK = threading.RLock()

SETTINGS_VERSION = 1
DEFAULTS: dict[str, Any] = {
    "version": SETTINGS_VERSION,
    "theme": "dispatch",
    "brain_order": "online_first",  # online_first | local_only
    "online_ok": False,  # the person agreed that pictures of the used window go to the online AI
    "local_model": "tiny",
    "allow_processor": False,  # local AI must use the graphics chip unless the person says otherwise
    "start_with_windows": False,
    "keep_awake": True,
    "auto_update": True,
    "update_tried": "",
    "park_minutes": 10,
    "ai_max_turns": 20,
    "browser": "",
    "ask_on_top": True,  # my questions also show over everything, when the app itself is not in front
    "bar_x": -1,  # where the person dragged the small bar to; -1: the lower right corner
    "bar_y": -1,
    "side_by_side": True,  # another task may use the screen while one waits for an answer
    "quiet": True,  # while the person uses the mouse, press buttons through Windows instead, where that works
    "close_popups": True,  # harmless ones only: "Not now", "No thanks", "Reject all"
    "welcome_done": False,
    "calm": False,
}
CHOICES = {
    "theme": {"dispatch", "night", "plum"},
    "brain_order": {"online_first", "local_only"},
    "local_model": {"tiny", "small", "medium"},
}


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.stem + "-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=1, ensure_ascii=False)
                handle.flush()
                os.fsync(handle.fileno())
            for attempt in range(6):  # a virus scanner can hold the old file for a moment on Windows
                try:
                    os.replace(tmp, path)
                    break
                except PermissionError:
                    if attempt == 5:
                        raise
                    time.sleep(0.1 * (attempt + 1))
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise


def read_json(path: Path, default: Any) -> Any:
    with _LOCK:
        if not path.exists():
            return default
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, type(default)):
                raise TypeError("unexpected shape")
            return data
        except (ValueError, TypeError):
            aside = path.with_name(f"{path.stem}.damaged-{int(time.time())}{path.suffix}")
            log.exception("%s could not be read; kept as %s", path.name, aside.name)
            shutil.copy2(path, aside)
            return default


class Settings:
    def __init__(self) -> None:
        self.path = data_dir() / "settings.json"
        raw = read_json(self.path, {})
        self.data = {**DEFAULTS}
        for key, value in raw.items():
            if key not in DEFAULTS:
                self.data[key] = value  # from a newer version: carried along, never thrown away
            elif self._ok(key, value):
                self.data[key] = value

    @staticmethod
    def _ok(key: str, value: Any) -> bool:
        if type(value) is not type(DEFAULTS[key]):
            return False
        return key not in CHOICES or value in CHOICES[key]

    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    def set(self, key: str, value: Any) -> None:
        if key not in DEFAULTS or key == "version" or not self._ok(key, value):
            raise ValueError("That setting can't be saved.")
        if key == "park_minutes":
            value = max(1, min(240, value))
        if key == "ai_max_turns":
            value = max(3, min(60, value))
        self.data[key] = value
        write_json(self.path, self.data)


def new_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]


class Folder:
    """One JSON file per item. A deleted item moves to 'trash' for 90 days, so it can be brought back."""

    def __init__(self, name: str) -> None:
        self.dir = data_dir() / name
        self.trash = self.dir / "trash"

    def _path(self, item_id: str, trash: bool = False) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", item_id or ""):
            raise ValueError("Unknown item.")
        return (self.trash if trash else self.dir) / f"{item_id}.json"

    def all(self, trash: bool = False) -> list[dict]:
        folder = self.trash if trash else self.dir
        items = [read_json(p, {}) for p in folder.glob("*.json") if ".damaged-" not in p.name] if folder.is_dir() else []
        return sorted((i for i in items if i.get("id")), key=lambda i: i.get("created", 0), reverse=True)

    def get(self, item_id: str) -> dict | None:
        return read_json(self._path(item_id), {}) or None

    def save(self, item: dict) -> dict:
        item.setdefault("id", new_id())
        item.setdefault("created", time.time())
        item["updated"] = time.time()
        write_json(self._path(item["id"]), item)
        return item

    def delete(self, item_id: str) -> None:
        source = self._path(item_id)
        if source.exists():
            self.trash.mkdir(parents=True, exist_ok=True)
            os.replace(source, self._path(item_id, trash=True))
            os.utime(self._path(item_id, trash=True))

    def restore(self, item_id: str) -> None:
        source = self._path(item_id, trash=True)
        if source.exists():
            os.replace(source, self._path(item_id))

    def empty_old(self, days: int = 90) -> None:
        limit = time.time() - days * 86400
        for path in self.trash.glob("*.json") if self.trash.is_dir() else []:
            if path.stat().st_mtime < limit:
                path.unlink(missing_ok=True)

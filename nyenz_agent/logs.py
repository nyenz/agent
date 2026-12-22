"""agent.log: technical details only. Never keys, questions, answers or what is on screen."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .paths import data_dir


def log_path() -> Path:
    return data_dir() / "logs" / "agent.log"


def setup() -> None:
    log_path().parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(log_path(), maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    logging.getLogger("comtypes").setLevel(logging.WARNING)

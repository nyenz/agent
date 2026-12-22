"""The AI brains. All three speak the same language (OpenAI-style chat), so one small client serves them all."""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from . import __version__, keys
from .store import Settings

log = logging.getLogger(__name__)


class BrainError(Exception):
    """Plain words for the person. `kind`: limit | key | offline | other."""

    def __init__(self, message: str, kind: str = "other", retry_after: float = 0.0) -> None:
        super().__init__(message)
        self.kind, self.retry_after = kind, retry_after


@dataclass
class Reply:
    text: str
    seconds: float
    tokens_in: int = 0
    tokens_out: int = 0


ONLINE = {
    "gemini": {"name": "Gemini Flash-Lite", "url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
               "model": "gemini-3.5-flash-lite", "company": "Google", "key_page": "https://aistudio.google.com/apikey"},
    "openrouter": {"name": "Gemma 4 (OpenRouter)", "url": "https://openrouter.ai/api/v1/chat/completions",
                   "model": "google/gemma-4-31b-it:free", "company": "OpenRouter", "key_page": "https://openrouter.ai/keys"},
}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A key is only ever sent to the address written above."""

    def redirect_request(self, *args, **kwargs):
        return None


_open = urllib.request.build_opener(NoRedirect).open


def chat(url: str, key: str, model: str, system: str, user: str, image: str = "", max_tokens: int = 300, timeout: float = 90,
         name: str = "The AI", extra: dict | None = None) -> Reply:
    content: object = user
    if image:
        content = [{"type": "image_url", "image_url": {"url": image}}, {"type": "text", "text": user}]
    body = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
            "max_tokens": max_tokens, "temperature": 0.1, **(extra or {})}
    headers = {"Content-Type": "application/json", "User-Agent": f"NyenzAgent/{__version__}"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    start = time.monotonic()
    try:
        with _open(urllib.request.Request(url, json.dumps(body).encode(), headers), timeout=timeout) as response:
            data = json.loads(response.read(4_000_000))
    except urllib.error.HTTPError as exc:
        detail = exc.read(2000).decode("utf-8", "replace")
        log.warning("%s answered with status %s", name, exc.code)
        if exc.code == 429:
            try:
                wait = float(exc.headers.get("Retry-After") or 0)
            except ValueError:
                wait = 0.0
            raise BrainError(f"{name} has reached its free limit for now.", "limit", wait) from exc
        if exc.code in (401, 403) or (exc.code == 400 and "api key" in detail.lower()):
            raise BrainError(f"{name} did not accept the key. Open AI brain and paste the key again.", "key") from exc
        if exc.code == 404:
            raise BrainError(f"{name} no longer offers this model. An app update will be needed.", "other") from exc
        if exc.code >= 500:
            raise BrainError(f"{name} is busy right now.", "limit", 30) from exc
        raise BrainError(f"{name} could not use that request.") from exc
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
        raise BrainError(f"{name} can't be reached. Check the internet connection.", "offline") from exc
    except ValueError as exc:
        raise BrainError(f"{name} sent an answer I couldn't read.") from exc
    try:
        text = data["choices"][0]["message"].get("content") or ""
    except (KeyError, IndexError, TypeError, AttributeError) as exc:
        raise BrainError(f"{name} sent an empty answer.") from exc
    if isinstance(text, list):
        text = "".join(str(p.get("text", "")) for p in text if isinstance(p, dict))
    usage = data.get("usage") or {}
    return Reply(text, time.monotonic() - start, int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))


class OnlineBrain:
    local = False

    def __init__(self, which: str) -> None:
        self.id, self.info = which, ONLINE[which]
        self.name = self.info["name"]
        self.resting_until = 0.0

    def ready(self) -> str:
        """'' when usable, else why not."""
        if not keys.load(self.id):
            return "No key yet."
        if time.time() < self.resting_until:
            return "Resting: the free limit was reached."
        return ""

    def ask(self, system: str, user: str, image: str = "", rules: str = "", max_tokens: int = 400) -> Reply:
        extra = {"reasoning_effort": "minimal"} if self.id == "gemini" else {}
        try:
            return chat(self.info["url"], keys.load(self.id), self.info["model"], system, user, image, max_tokens, name=self.name, extra=extra)
        except BrainError as exc:
            if exc.kind == "limit":
                self.resting_until = time.time() + max(60.0, exc.retry_after)
            raise


class LocalBrain:
    local = True
    id = "local"

    def __init__(self, engine) -> None:
        self.engine = engine

    @property
    def name(self) -> str:
        return self.engine.model_name()

    def ready(self) -> str:
        return self.engine.why_not()

    def ask(self, system: str, user: str, image: str = "", rules: str = "", max_tokens: int = 160) -> Reply:
        return self.engine.ask(system, user, image, rules, max_tokens)


class Brains:
    """Picks the brain for each step: the person's order, skipping one that is resting, has no key, or is offline."""

    def __init__(self, settings: Settings, engine) -> None:
        self.settings = settings
        self.local = LocalBrain(engine)
        self.online = {name: OnlineBrain(name) for name in ONLINE}

    def order(self) -> list:
        if self.settings["brain_order"] == "local_only" or not self.settings["online_ok"]:
            return [self.local]
        return [self.online["gemini"], self.online["openrouter"], self.local]

    def ask(self, make, notify=lambda _t: None) -> tuple[Reply, object]:
        """`make(brain)` gives (system, user, image, rules). Returns the reply and the brain that gave it."""
        problems: list[str] = []
        for brain in self.order():
            why = brain.ready()
            if why:
                problems.append(f"{brain.name}: {why}")
                continue
            try:
                return brain.ask(*make(brain)), brain
            except BrainError as exc:
                problems.append(f"{brain.name}: {exc}")
                notify(f"{exc} Trying the next brain.")
        raise BrainError("No AI brain can answer right now. " + " ".join(problems))

"""Talking instead of typing. The microphone is open only between pressing the button and the end of what is said, and
the words are written on this laptop: nothing goes to the internet, and the recording is deleted at once.

The writing runs as a small program of its own, so the memory is free again a moment later and a crash there can't hurt the app.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

from .brains import BrainError
from .local_ai import NO_WINDOW, fetch
from .paths import models_dir

log = logging.getLogger(__name__)
FILE, SIZE = "ggml-small-q5_1.bin", 190085487
SHA = "ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb"
URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/" + FILE
RATE = 16000
BLOCK = 0.1  # seconds of sound looked at together
SILENCE, NOTHING, LONGEST = 1.8, 8.0, 90.0  # stop after this much silence, when nothing is said, and in any case
HINT = "Open Notepad. Ask ChatGPT, Claude and Gemini. Search for it in Brave. Log out."  # words it should expect
NOISE = re.compile(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*|♪")  # [BLANK_AUDIO], (music)


class Ears:
    """Decides from the loudness when the person started and stopped talking, whatever the noise in the room."""

    def __init__(self) -> None:
        self.floor, self.heard, self.quiet, self.time = 0.0, 0.0, 0.0, 0.0

    def feed(self, loud: float) -> str:
        """One block of sound (0 to 1). Returns '' to go on, 'done' or 'nothing'."""
        self.time = round(self.time + BLOCK, 2)
        self.floor = min(loud, 0.03) if self.time <= BLOCK * 1.5 else min(loud, self.floor * 1.002)  # follows a noisier room only slowly
        if loud > max(0.006, self.floor * 2.5):
            self.heard, self.quiet = round(self.heard + BLOCK, 2), 0.0
        else:
            self.quiet = round(self.quiet + BLOCK, 2)
        if self.time >= LONGEST:
            return "done" if self.heard >= 0.3 else "nothing"
        if self.heard >= 0.3:
            return "done" if self.quiet >= SILENCE else ""
        return "nothing" if self.time >= NOTHING else ""


def tidy(parts: list[str]) -> str:
    text = " ".join(NOISE.sub(" ", " ".join(parts)).split())
    return re.sub(r"\b(chat|check) ?gpt\b", "ChatGPT", text, flags=re.IGNORECASE)


def write_down(sound: str, model: str, hint: str) -> list[str]:
    """What the small program does: sound in, words out."""
    import numpy as np
    from pywhispercpp.model import Model

    with wave.open(sound) as w:
        data = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
    top = float(np.abs(data).max(initial=0))
    if top > 0:
        data = data * min(12.0, 0.8 / top)  # a soft voice or a weak laptop microphone
    seconds = len(data) / RATE
    data = np.concatenate([data, np.zeros(RATE // 2, np.float32)])
    threads = max(2, min(6, (os.cpu_count() or 4) // 2))
    # False, not None: the installed program has no console, and hiding the log would need one
    ear = Model(model, redirect_whispercpp_logs_to=False, n_threads=threads, print_progress=False, print_realtime=False)
    # looking at 15 instead of 30 seconds takes half the time and hears the same
    said = ear.transcribe(data, language="en", initial_prompt=hint, no_context=True, audio_ctx=768 if seconds < 13 else 0)
    return [s.text for s in said]


def helper(args: list[str]) -> int:
    """`--write-down sound.wav model words.json hint`"""
    sound, model, out, hint = args
    try:
        words = write_down(sound, model, hint)
    except Exception as exc:  # the installed program has no window for errors, so they go in a file
        Path(out).with_suffix(".error").write_text(f"{type(exc).__name__}: {exc}", encoding="utf-8")
        return 1
    Path(out).write_text(json.dumps(words), encoding="utf-8")
    return 0


class Voice:
    def __init__(self, changed=lambda: None) -> None:
        self.changed = changed
        self.state, self.level, self.text, self.error, self.count = "idle", 0.0, "", "", 0
        self.download: dict | None = None
        self._stop, self._cancel, self._busy = threading.Event(), threading.Event(), threading.Lock()

    @property
    def file(self) -> Path:
        return models_dir() / "speech" / FILE

    def here(self) -> bool:
        return self.file.is_file() and self.file.stat().st_size == SIZE

    def status(self) -> dict:
        d = {k: v for k, v in self.download.items() if k != "stop"} if self.download else None
        return {"here": self.here(), "size": SIZE, "state": self.state, "level": round(self.level, 2), "text": self.text, "error": self.error,
                "count": self.count, "download": d}

    # ------------------------------------------------------------ the model
    def get(self) -> None:
        if self.download and not (self.download["error"] or self.download["finished"]):
            return
        state = {"done": 0, "total": SIZE, "error": "", "finished": False, "stop": threading.Event()}
        self.download = state

        def work() -> None:
            try:
                self.file.parent.mkdir(parents=True, exist_ok=True)
                if not self.here():
                    fetch(URL, self.file, SIZE, SHA, lambda have: state.update(done=have), state["stop"].is_set)
                state["finished"] = True
            except InterruptedError:
                self.download = None
            except BrainError as exc:
                state["error"] = str(exc)
            except OSError:
                log.exception("Speech download failed")
                state["error"] = "The file couldn't be saved. Check the free space, then press Download again."
            self.changed()

        threading.Thread(target=work, name="speech-download", daemon=True).start()

    def remove(self) -> None:
        self.cancel()
        self.file.unlink(missing_ok=True)
        self.download = None

    # ------------------------------------------------------------ listening
    def start(self) -> None:
        if not self.here():
            raise ValueError("Download the hearing part first.")
        if not self._busy.acquire(blocking=False):
            raise ValueError("I am still writing down what you said.")
        self._stop.clear()
        self._cancel.clear()
        self.state, self.error, self.level = "listening", "", 0.0
        threading.Thread(target=self._work, name="listening", daemon=True).start()

    def finish(self) -> None:
        self._stop.set()

    def cancel(self) -> None:
        self._cancel.set()
        self._stop.set()

    def _work(self) -> None:
        folder = Path(tempfile.mkdtemp(prefix="nyenz-voice-"))
        try:
            sound = folder / "said.wav"
            if self._listen(sound) and not self._cancel.is_set():
                self.state = "writing"
                self.changed()
                words = self.words(sound, folder)
                if words and not self._cancel.is_set():
                    self.text, self.count = words, self.count + 1
                elif not self._cancel.is_set():
                    self.error = "I heard something, but no words. Try again, closer to the microphone."
        except Exception as exc:
            log.exception("Listening failed")
            self.error = str(exc) if isinstance(exc, ValueError) else "Listening didn't work. The details are in the log (Settings, Open log)."
        finally:
            for f in folder.glob("*"):
                f.unlink(missing_ok=True)
            folder.rmdir()
            self.state, self.level = "idle", 0.0
            self._busy.release()
            self.changed()

    def _listen(self, sound: Path) -> bool:
        ears, blocks = Ears(), []
        for data in self.microphone():
            loud = _loudness(data)
            blocks.append(data)
            self.level = min(1.0, loud * 9)
            self.changed()
            what = ears.feed(loud)
            if what == "nothing":
                self.error = "I heard nothing. Check that the right microphone is on and allowed: Windows Settings, Privacy, Microphone."
                return False
            if what == "done" or self._stop.is_set():
                break
        if not blocks or self._cancel.is_set():
            return False
        with wave.open(str(sound), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(b"".join(blocks))
        return True

    def microphone(self):
        """Blocks of 16-bit sound from the usual microphone."""
        import queue

        import sounddevice as sd

        line: queue.Queue = queue.Queue()
        try:
            stream = sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=int(RATE * BLOCK), callback=lambda data, _n, _t, _s: line.put(bytes(data)))
            stream.start()
        except sd.PortAudioError as exc:
            log.warning("Microphone: %s", exc)
            raise ValueError("I can't use the microphone. Look in Windows Settings, Privacy, Microphone, and switch on Let desktop apps use it.") from exc
        try:
            while True:
                try:
                    yield line.get(timeout=3)
                except queue.Empty:
                    raise ValueError("The microphone gives no sound. Plug it in again or choose another one in Windows Settings, Sound.") from None
        finally:
            stream.stop()
            stream.close()

    def words(self, sound: Path, folder: Path) -> str:
        me = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, str(Path(__file__).resolve().parent.parent / "app.py")]
        out = folder / "words.json"
        began = time.monotonic()
        try:
            done = subprocess.run([*me, "--write-down", str(sound), str(self.file), str(out), HINT], timeout=180, creationflags=NO_WINDOW, capture_output=True)
        except subprocess.TimeoutExpired:
            raise ValueError("Writing it down took too long. Say it in shorter pieces.") from None
        if done.returncode or not out.is_file():
            why = out.with_suffix(".error")
            log.error("Writing down failed (%s): %s", done.returncode, why.read_text(encoding="utf-8") if why.is_file() else done.stderr[-1500:].decode(errors="replace"))
            raise ValueError("I couldn't write down what you said. The details are in the log (Settings, Open log).")
        log.info("Wrote down speech in %.1f s", time.monotonic() - began)  # never the words themselves
        return tidy(json.loads(out.read_text(encoding="utf-8")))


def _loudness(data: bytes) -> float:
    """0 to 1, without needing numpy in the app itself."""
    from array import array

    some = array("h", data)[::4]
    return (sum(v * v for v in some) / max(1, len(some))) ** 0.5 / 32768

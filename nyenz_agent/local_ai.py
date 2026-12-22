"""The AI that runs on this laptop: download once, check every byte, run on the graphics chip.

The engine (llama.cpp, MIT) ships inside the app. It listens only on this computer, behind a random password, and is
switched off after ten quiet minutes so the memory is free again.
"""

from __future__ import annotations

import hashlib
import logging
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import __version__
from .brains import BrainError, Reply, chat
from .paths import engine_exe, models_dir
from .store import Settings

log = logging.getLogger(__name__)
HF = "https://huggingface.co/unsloth/{repo}/resolve/{rev}/{file}"

MODELS = {
    "tiny": {"name": "Qwen 3.5 0.8B", "label": "Smallest", "about": "Fastest. For testing speed; it makes more mistakes.",
             "repo": "Qwen3.5-0.8B-GGUF", "rev": "6ab461498e2023f6e3c1baea90a8f0fe38ab64d0",
             "files": [("Qwen3.5-0.8B-Q4_K_M.gguf", 532517120, "bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517"),
                       ("mmproj-F16.gguf", 204987232, "56e4c6cfe73b0c82e3e82bc518d7591997e61d81f723fc41a586f4fa69ea2453")]},
    "small": {"name": "Qwen 3.5 2B", "label": "Middle", "about": "Slower, understands more.",
              "repo": "Qwen3.5-2B-GGUF", "rev": "f6d5376be1edb4d416d56da11e5397a961aca8ae",
              "files": [("Qwen3.5-2B-Q4_K_M.gguf", 1280835840, "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223"),
                        ("mmproj-F16.gguf", 668227264, "7035e9cb8d7c6a9681d07eef9a364783e86ea4cd73faab2eabb4f43a101830c7")]},
    "medium": {"name": "Qwen 3.5 4B", "label": "Smartest", "about": "The best this laptop can hold. The slowest too.",
               "repo": "Qwen3.5-4B-GGUF", "rev": "e87f176479d0855a907a41277aca2f8ee7a09523",
               "files": [("Qwen3.5-4B-Q4_K_M.gguf", 2740937888, "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4"),
                         ("mmproj-F16.gguf", 672423616, "cd88edcf8d031894960bb0c9c5b9b7e1fea6ebee02b9f7ce925a00d12891f864")]},
}
QUIET_SECONDS = 600
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def size_of(model: str) -> int:
    return sum(f[1] for f in MODELS[model]["files"])


def folder_of(model: str) -> Path:
    return models_dir() / model


def installed(model: str) -> bool:
    return all((folder_of(model) / name).is_file() and (folder_of(model) / name).stat().st_size == size for name, size, _ in MODELS[model]["files"])


def fetch(url: str, target: Path, size: int, sha: str, progress, stopped) -> None:
    """Download with resume: a cut internet connection carries on from where it stopped."""
    part = target.with_name(target.name + ".part")
    tries = 0
    while True:
        have = part.stat().st_size if part.exists() else 0
        if have > size:
            part.unlink()
            have = 0
        if have == size:
            break
        try:
            request = urllib.request.Request(url, headers={"User-Agent": f"NyenzAgent/{__version__}", **({"Range": f"bytes={have}-"} if have else {})})
            with urllib.request.urlopen(request, timeout=30) as response:
                if have and response.status != 206:
                    have = 0
                with part.open("ab" if have else "wb") as out:
                    while block := response.read(1 << 18):
                        if stopped():
                            raise InterruptedError
                        out.write(block)
                        have += len(block)
                        progress(have)
            tries = 0 if have == size else tries + 1
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            if isinstance(exc, InterruptedError):
                raise
            tries += 1
            log.info("Model download interrupted (%s), try %s", type(exc).__name__, tries)
        if tries >= 8:
            raise BrainError("The download keeps stopping. Check the internet, then press Download again: it carries on from here.", "offline")
        if tries:
            for _ in range(min(30, 2**tries) * 4):
                if stopped():
                    raise InterruptedError
                time.sleep(0.25)
    digest = hashlib.sha256()
    with part.open("rb") as handle:
        while block := handle.read(1 << 20):
            digest.update(block)
    if digest.hexdigest() != sha:
        part.unlink()
        raise BrainError("The downloaded file was damaged, so I removed it. Press Download again.")
    part.replace(target)


def parse_devices(output: str) -> list[dict]:
    """Graphics chips from `llama-server --list-devices`."""
    return [{"id": m[1], "name": m[2].strip()} for m in re.finditer(r"^\s*(Vulkan\d+|CUDA\d+|SYCL\d+|Metal\w*)\s*:\s*(.+?)(?:\s*\(\d+ MiB.*\))?\s*$", output, re.M)]


def _tie_to_us(process: subprocess.Popen) -> None:
    """On Windows: if Nyenz Automation Agent ends for any reason, Windows ends the engine too."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", wintypes.DWORD), ("c", ctypes.c_size_t), ("d", ctypes.c_size_t),
                    ("e", wintypes.DWORD), ("f", ctypes.c_size_t), ("g", wintypes.DWORD), ("h", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("Basic", Basic), ("io", ctypes.c_uint64 * 6), ("m", ctypes.c_size_t * 4)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = wintypes.HANDLE
    k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    job = k.CreateJobObjectW(None, None)
    info = Extended()
    info.Basic.LimitFlags = 0x2000
    if job and k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        k.AssignProcessToJobObject(job, int(process._handle))
    process._job = job  # kept open for as long as the engine lives


class LocalAI:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.lock = threading.RLock()
        self.process: subprocess.Popen | None = None
        self.port, self.password, self.running_model = 0, "", ""
        self.on_graphics = False
        self.last_used = 0.0
        self.devices: list[dict] | None = None
        self.download: dict | None = None  # {model, done, total, speed, error, stop}
        self.last_error = ""
        self.changes, self._disk = 0, None
        threading.Thread(target=self._sweep, name="engine-sweeper", daemon=True).start()

    # ------------------------------------------------------------ status
    def model_name(self) -> str:
        return MODELS[self.settings["local_model"]]["name"] + " (this laptop)"

    def why_not(self) -> str:
        if not engine_exe().is_file():
            return "The AI engine is missing. Install the app again."
        if not installed(self.settings["local_model"]):
            return "Not downloaded yet."
        if not self.graphics() and not self.settings["allow_processor"]:
            return "No graphics chip was found for it."
        return ""

    def graphics(self) -> list[dict]:
        if self.devices is None:
            try:
                done = subprocess.run([str(engine_exe()), "--list-devices"], capture_output=True, text=True, timeout=40, creationflags=NO_WINDOW,
                                      errors="replace", cwd=engine_exe().parent)
                self.devices = parse_devices(done.stdout + "\n" + done.stderr)
                log.info("Graphics found for the local AI: %s", self.devices)
            except (OSError, subprocess.TimeoutExpired):
                log.exception("Could not ask the engine for graphics chips")
                return []
        return self.devices

    def _on_disk(self) -> tuple[dict, int]:
        """Which models are here, and the free space. Looked up again after 5 seconds or when a download or removal changed it."""
        state = self.download or {}
        mark = (state.get("model"), state.get("finished"), state.get("error"), self.changes)
        if self._disk is None or self._disk[0] != mark or time.monotonic() - self._disk[1] > 5:
            self._disk = (mark, time.monotonic(), {key: installed(key) for key in MODELS}, shutil.disk_usage(models_dir()).free // 10**8 * 10**8)
        return self._disk[2], self._disk[3]

    def status(self) -> dict:
        here, free = self._on_disk()
        models = [{"id": key, "name": m["name"], "label": m["label"], "about": m["about"], "size": size_of(key), "installed": here[key],
                   "chosen": key == self.settings["local_model"]} for key, m in MODELS.items()]
        download = {k: v for k, v in self.download.items() if k != "stop"} if self.download else None
        return {"models": models, "download": download, "running": bool(self.process and self.process.poll() is None),
                "on_graphics": self.on_graphics, "graphics": self.devices, "error": self.last_error, "free": free}

    # ------------------------------------------------------------ download
    def start_download(self, model: str) -> None:
        if model not in MODELS:
            raise ValueError("Unknown model.")
        if self.download and not self.download.get("error") and not self.download.get("finished"):
            raise ValueError("A download is already running.")
        have = sum(p.stat().st_size for p in folder_of(model).glob("*")) if folder_of(model).is_dir() else 0
        if shutil.disk_usage(models_dir()).free < size_of(model) - have + 500_000_000:
            raise ValueError("There isn't enough free space on this laptop for that model.")
        stop = threading.Event()
        self.download = {"model": model, "done": 0, "total": size_of(model), "speed": 0, "error": "", "checking": False, "finished": False, "stop": stop}
        threading.Thread(target=self._download, args=(model, self.download, stop), name="model-download", daemon=True).start()

    def _download(self, model: str, state: dict, stop: threading.Event) -> None:
        info, base = MODELS[model], 0
        folder_of(model).mkdir(parents=True, exist_ok=True)
        marks = [(time.monotonic(), 0)]
        try:
            for name, size, sha in info["files"]:
                target = folder_of(model) / name
                if not (target.is_file() and target.stat().st_size == size):
                    def progress(have: int, base: int = base) -> None:
                        state["done"] = base + have
                        now = time.monotonic()
                        if now - marks[-1][0] > 1:
                            marks.append((now, state["done"]))
                            del marks[:-8]
                            state["speed"] = max(0, (marks[-1][1] - marks[0][1]) / max(0.1, marks[-1][0] - marks[0][0]))

                    fetch(HF.format(repo=info["repo"], rev=info["rev"], file=name), target, size, sha, progress, stop.is_set)
                base += size
                state["done"] = base
            state["finished"] = True
            self.settings.set("local_model", model)
        except InterruptedError:
            self.download = None
        except BrainError as exc:
            state["error"] = str(exc)
        except OSError:
            log.exception("Model download failed")
            state["error"] = "The file couldn't be saved. Check the free space, then press Download again."

    def stop_download(self) -> None:
        if self.download:
            self.download["stop"].set()

    def remove(self, model: str) -> None:
        if model not in MODELS:
            raise ValueError("Unknown model.")
        if self.running_model == model:
            self.stop()
        shutil.rmtree(folder_of(model), ignore_errors=True)
        self.changes += 1

    # ------------------------------------------------------------ engine
    def start(self) -> None:
        with self.lock:
            model = self.settings["local_model"]
            if self.process and self.process.poll() is None and self.running_model == model:
                return
            self.stop()
            why = self.why_not()
            if why:
                raise BrainError(why)
            chips = self.graphics()
            files = [str(folder_of(model) / f[0]) for f in MODELS[model]["files"]]
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                self.port = probe.getsockname()[1]
            self.password = secrets.token_urlsafe(24)
            command = [str(engine_exe()), "-m", files[0], "--mmproj", files[1], "--host", "127.0.0.1", "--port", str(self.port),
                       "-c", "8192", "-np", "1", "--image-max-tokens", "768"]
            command += ["-ngl", "99", "--device", chips[0]["id"]] if chips else ["-ngl", "0"]
            import os

            log.info("Starting the local AI: %s on %s", model, chips[0]["name"] if chips else "the processor")
            from .logs import log_path

            log_path().parent.mkdir(parents=True, exist_ok=True)
            out = (log_path().parent / "engine.log").open("wb")
            self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=out, creationflags=NO_WINDOW,
                                            cwd=engine_exe().parent, env={**os.environ, "LLAMA_API_KEY": self.password})
            out.close()
            _tie_to_us(self.process)
            self.running_model, self.on_graphics = model, bool(chips)
            end = time.monotonic() + 180
            while time.monotonic() < end:
                if self.process.poll() is not None:
                    self.last_error = "The local AI stopped while starting. Close big programs to free memory, or pick a smaller model."
                    self.process = None
                    raise BrainError(self.last_error)
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=2) as response:
                        if response.status == 200:
                            self.last_error, self.last_used = "", time.monotonic()
                            return
                except (urllib.error.URLError, OSError):
                    time.sleep(0.3)
            self.stop()
            raise BrainError("The local AI took too long to start.")

    def ask(self, system: str, user: str, image: str = "", rules: str = "", max_tokens: int = 160) -> Reply:
        with self.lock:
            self.start()
            self.last_used = time.monotonic()
            try:
                return chat(f"http://127.0.0.1:{self.port}/v1/chat/completions", self.password, "local", system, user, image, max_tokens, timeout=300,
                            name="The AI on this laptop", extra={"chat_template_kwargs": {"enable_thinking": False}, "cache_prompt": True,
                                   **({"grammar": rules} if rules else {})})
            finally:
                self.last_used = time.monotonic()

    def stop(self) -> None:
        with self.lock:
            if self.process and self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(10)
                except subprocess.TimeoutExpired:
                    self.process.kill()
            self.process, self.running_model = None, ""

    def _sweep(self) -> None:
        while True:
            time.sleep(20)
            if self.process and time.monotonic() - self.last_used > QUIET_SECONDS and self.lock.acquire(blocking=False):
                try:
                    if time.monotonic() - self.last_used > QUIET_SECONDS:
                        self.stop()
                finally:
                    self.lock.release()

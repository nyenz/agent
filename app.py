"""Nyenz Automation Agent.

    app.py                 open the app
    app.py --background    start beside the clock, without a window (used when Windows starts)
    app.py --self-test     check that every part of the installed app is there and works, then exit (0 = good)
"""

from __future__ import annotations

import argparse
import logging
import os
import socket
import sys
import threading
import traceback

from nyenz_agent import APP_NAME, __version__, logs, paths

log = logging.getLogger("nyenz_agent")
PORT_FILE = "open.port"


def self_test() -> int:
    """Run by the installer after an update. Anything missing here brings the old version back. So does getting stuck."""
    pretend = os.environ.get("NYENZ_AGENT_FAIL_SELF_TEST", "")

    def stuck() -> None:
        frames = sys._current_frames().get(threading.main_thread().ident)
        log.error("Self-test got stuck at:\n%s", "".join(traceback.format_stack(frames)) if frames else "?")
        logging.shutdown()
        os._exit(4)

    limit = threading.Timer(8 if pretend == "hang" else 100, stuck)
    limit.daemon = True
    limit.start()
    if pretend == "hang":
        threading.Event().wait()
    if pretend:
        return 3
    try:
        for name in ("index.html", "app.css", "app.js"):
            assert (paths.ui_dir() / name).stat().st_size > 500, f"screen file {name}"
        for name in ("manifest.json", "worker.js", "early.js", "page.js"):
            assert (paths.program_dir() / "nyenz_agent" / "addon" / name).stat().st_size > 300, f"add-on file {name}"
        import mss
        import pystray
        import webview
        from PIL import Image

        from nyenz_agent import accounts, api, laptop, local_ai, voice
        from nyenz_agent.desktop import looks

        assert looks and accounts and laptop and voice
        assert mss and pystray and webview and Image and api
        if sys.platform == "win32":
            from nyenz_agent.desktop import real_desktop

            desk = real_desktop()
            desk.windows()
            desk.focused()
            desk.locked()
            import subprocess

            import clr  # noqa: F401  the window needs it

            out = subprocess.run([str(paths.engine_exe()), "--version"], capture_output=True, text=True, timeout=60, creationflags=local_ai.NO_WINDOW,
                                 cwd=paths.engine_exe().parent, errors="replace")
            assert out.returncode == 0, "the AI engine"
            import sounddevice
            from pywhispercpp.model import Model

            assert sounddevice and Model, "hearing"
        log.info("Self-test passed (%s)", __version__)
        return 0
    except Exception:
        log.exception("Self-test failed")
        return 1


def already_open(show: bool) -> bool:
    """Only one copy runs. A second start just shows the first one's window."""
    try:
        port, word = (paths.data_dir() / PORT_FILE).read_text().split()
        with socket.create_connection(("127.0.0.1", int(port)), timeout=1.5) as line:
            line.settimeout(1.5)
            line.sendall(f"{word} {'show' if show else 'hello'}\n".encode())
            return line.recv(16) == b"nyenz-agent"
    except (OSError, ValueError):
        return False


def listen(on_show) -> None:
    import secrets

    server = socket.create_server(("127.0.0.1", 0))
    word = secrets.token_hex(16)
    (paths.data_dir() / PORT_FILE).write_text(f"{server.getsockname()[1]} {word}")

    def loop() -> None:
        while True:
            line, _ = server.accept()
            with line:
                try:
                    line.settimeout(2)
                    said = line.recv(100).decode("ascii", "replace").split()
                    if len(said) == 2 and secrets.compare_digest(said[0], word):
                        line.sendall(b"nyenz-agent")
                        if said[1] == "show":
                            on_show()
                except OSError:
                    continue

    threading.Thread(target=loop, name="one-copy", daemon=True).start()


def tell(text: str) -> None:
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, 0x40)


def main() -> int:
    parser = argparse.ArgumentParser(prog=APP_NAME)
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--write-down", nargs=4, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.write_down:
        from nyenz_agent.voice import helper

        return helper(args.write_down)
    logs.setup()
    threading.excepthook = lambda a: log.error("Error in a helper", exc_info=(a.exc_type, a.exc_value, a.exc_traceback))
    if args.self_test:
        return self_test()
    if already_open(show=not args.background):
        return 0
    try:
        from nyenz_agent.shell import run

        return run(background=args.background, listen=listen)
    except Exception:
        log.exception("The app could not open")
        tell("Nyenz Automation Agent could not open. If it keeps happening, install it again: your tasks and answers are kept.")
        return 1


if __name__ == "__main__":
    sys.exit(main())

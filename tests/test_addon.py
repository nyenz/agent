"""The background work with the real add-on in a real Chrome. Nothing here uses a mouse, a keyboard or the clipboard."""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from conftest import wait_for
from fakes import FakeDesktop

CHROME = os.environ.get("CHROME") or shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chrome")
pytestmark = pytest.mark.skipif(not CHROME or not shutil.which("Xvfb") or sys.platform == "win32", reason="no Chrome with a screen here")
PAGES = Path(__file__).parent / "pages"


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *_a):
        pass


@pytest.fixture(scope="module")
def site():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(PAGES)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


@pytest.fixture(scope="module")
def screen():
    """A screen that nobody sees: opening a page in a running Chrome needs one."""
    number = f":{90 + os.getpid() % 400}"
    x = subprocess.Popen(["Xvfb", number, "-screen", "0", "1366x768x24"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.5)
    yield number
    x.terminate()


@pytest.fixture
def back(make, tmp_path, screen):
    """A runner whose browser is a real Chrome with the add-on in it, and the pretend desktop for everything else."""
    desk = FakeDesktop()
    r = make(desk)
    r.speed = 0.3  # a real browser needs real time
    r.bridge.start()
    chrome = tmp_path / "chrome.sh"
    chrome.write_text(f'#!/bin/sh\nDISPLAY={screen} exec "{CHROME}" --no-sandbox --no-first-run --user-data-dir="{tmp_path}/profile" '
                      f'--load-extension="{r.bridge.folder()}" --disable-features=DisableLoadExtensionCommandLineSwitch "$@" >"{tmp_path}/chrome.log" 2>&1\n')
    chrome.chmod(0o755)
    main = subprocess.Popen([str(chrome), "about:blank"])
    wait_for(lambda: r.bridge.clients, 60)  # two Chromes starting in the same instant on one profile spoil its files
    desk.installed = [{"id": "chrome", "name": "Chrome", "exe": str(chrome), "profiles": []}]
    yield r, desk
    r.bridge.close()
    main.terminate()
    subprocess.run(["pkill", "-f", f"{tmp_path}/profile"], check=False)
    main.wait(10)


def finish(r, run_id, status="done", seconds=120):
    run = r.items[run_id]
    try:
        wait_for(lambda: run["status"] in {"done", "failed", "stopped", "needs_you"}, seconds)
    except AssertionError:
        began = run["log"][0]["t"]
        raise AssertionError([(round(x["t"] - began, 1), x["text"]) for x in run["log"]], run["now"]) from None
    assert run["status"] == status, ([x["text"] for x in run["log"]], run["ask"], run["error"])
    return run


def test_his_own_job_runs_behind_his_back(back, site):
    """Write hi, wait, copy the answer, paste it in the same chat, wait. With another model."""
    r, desk = back
    run = finish(r, r.add("hi", [
        {"kind": "open", "what": f"{site}/claude.html", "window": "C"}, {"kind": "model", "window": "C", "model": "Haiku 5.5", "effort": "Low"},
        {"kind": "send", "window": "C", "text": "hi"}, {"kind": "read", "window": "C", "save": "One"},
        {"kind": "send", "window": "C", "text": "{{One}}"}, {"kind": "read", "window": "C", "save": "Two"}], background=True))
    log = [x["text"] for x in run["log"]]
    assert run["saved"]["One"] == "Hi bb! What are you working on today?", log
    assert run["saved"]["Two"] == "Number 2 with Haiku 5.5: you sent 37 letters back to me.", log
    assert any("own \"Copy\" button" in x for x in log) and "Changed the effort to Low" in log, log
    assert desk.keys == [] and desk.mouse == (0, 0) and desk.clip == "what the person had copied" and desk.opened == [], "his mouse, keys and clipboard were left alone"


def test_two_at_once_while_the_person_uses_the_laptop(back, site):
    from nyenz_agent import steps

    r, _desk = back
    r.person_idle = lambda: 0.0
    r.is_locked = lambda: True
    chats = [{"name": n, "url": f"{site}/chat.html?name={n}&copy=1&popup=1"} for n in ("One", "Two")]
    plan = {"mode": "pass", "note": "Improve:", "chats": chats}
    ids = [r.add(f"t{n}", steps.chat_steps(plan | {"question": f"Azolla number {n}\nis a small fern"}), background=True) for n in range(2)]
    for run_id in ids:
        run = finish(r, run_id)
        assert run["saved"]["One"].startswith("**One answer 1") and "let fern = 1;" in run["saved"]["One"]
        assert "first word was Improve" in run["saved"]["Two"]


def test_a_shop_a_file_and_a_human_check(back, site, home):
    r, _desk = back
    given = home / "farm plan.txt"
    given.write_text("azolla pond")
    finish(r, r.add("shop", [{"kind": "open", "what": f"{site}/shop.html", "window": "S"}, {"kind": "type", "what": "Search products", "text": "fern", "window": "S"},
                             {"kind": "button", "what": "Search", "window": "S"}, {"kind": "button", "what": "Cart", "window": "S"},
                             {"kind": "open", "what": f"{site}/chat.html?name=F", "window": "F"}, {"kind": "attach", "what": str(given), "window": "F"},
                             {"kind": "send", "text": "read it", "window": "F"}, {"kind": "read", "window": "F", "save": "Answer"}], background=True))
    check = r.add("check", [{"kind": "open", "what": f"{site}/chat.html?name=G&check=1", "window": "G"},
                            {"kind": "send", "text": "hello", "window": "G"}], background=True)
    wait_for(lambda: r.items[check]["status"] == "needs_you", 40)
    assert r.items[check]["ask"]["kind"] == "check" and r.items[check]["ask"]["page"], "it never clicks that box itself"
    r.show_page(check)
    r.stop(check)
    wait_for(lambda: r.items[check]["status"] == "stopped")


def test_what_needs_the_screen_is_said_before_it_starts(make):
    from nyenz_agent.background import why_not

    assert why_not([{"kind": "open", "what": "Notepad"}]).startswith('Step 1 opens "Notepad"')
    assert why_not([{"kind": "open", "what": "claude.ai/new"}, {"kind": "press", "keys": "return"}]) == ""
    assert "Step 2 presses ctrl+t" in why_not([{"kind": "open", "what": "claude.ai"}, {"kind": "press", "keys": "ctrl+t"}])
    r = make(FakeDesktop())
    with pytest.raises(ValueError, match="only use web pages"):
        r.add("no", [{"kind": "open", "what": "Notepad"}], background=True)


def test_only_the_add_on_is_let_in(make):
    r = make(FakeDesktop())
    r.bridge.start()

    def knock(**headers):
        req = urllib.request.Request(f"http://127.0.0.1:{r.bridge.port}/done", json.dumps({"me": "x", "id": "1"}).encode(), headers)
        try:
            return urllib.request.urlopen(req, timeout=5).status
        except urllib.error.HTTPError as exc:
            return exc.code

    assert knock() == 403 and knock(**{"X-Nyenz": "guess"}) == 403
    assert knock(**{"X-Nyenz": r.bridge.secret, "Origin": "https://evil.example"}) == 403, "a website can't use it, even with the word"
    assert knock(**{"X-Nyenz": r.bridge.secret}) == 200
    r.bridge.close()
    assert time.time() > 0

"""On a real Windows desktop: real Edge, real Notepad, real mouse, keyboard, clipboard and window reading.

Runs only when NYENZ_AGENT_REAL=1, because it moves the mouse.
"""

import os
import sys
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from conftest import wait_for

pytestmark = pytest.mark.skipif(sys.platform != "win32" or not os.environ.get("NYENZ_AGENT_REAL"), reason="needs a real Windows desktop")
SHOTS = os.environ.get("SHOTS")


@pytest.fixture(scope="module")
def site():
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *_a):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(Path(__file__).parent / "pages")))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


@pytest.fixture(scope="module")
def desk():
    from nyenz_agent.desktop import real_desktop

    return real_desktop()


@pytest.fixture
def runner(desk, home):
    from nyenz_agent.brains import Brains
    from nyenz_agent.local_ai import LocalAI
    from nyenz_agent.runner import Runner
    from nyenz_agent.store import Settings

    settings = Settings()
    settings.set("browser", "edge")
    settings.set("allow_processor", True)
    engine = LocalAI(settings)
    r = Runner(desk, Brains(settings, engine), settings, watch_input=True)
    r.start()
    yield r
    r.closing = True
    r.stop_flag.set()
    r.thread.join(10)
    engine.stop()


def picture(name):
    if SHOTS:
        import mss
        import mss.tools

        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        with mss.mss() as g:
            shot = g.grab(g.monitors[1])
            mss.tools.to_png(shot.rgb, shot.size, output=str(Path(SHOTS) / f"{name}.png"))


def finish(r, run_id, status="done", seconds=240):
    try:
        wait_for(lambda: r.items[run_id]["status"] in {"done", "failed", "stopped", "needs_you"}, seconds)
    finally:
        picture(f"{r.items[run_id]['name']}-end")
    run = r.items[run_id]
    if run["status"] != status:
        print(ascii([x["text"] for x in run["log"]]), ascii(run.get("ask")), ascii(run.get("error")))
    assert run["status"] == status
    return run


def test_the_computer_answers(desk):
    assert desk.locked() is False
    old = desk.get_clipboard()
    desk.set_clipboard("line one\nline two \u00e9 \U0001f33f")
    assert desk.get_clipboard().replace("\r\n", "\n") == "line one\nline two \u00e9 \U0001f33f"
    desk.set_clipboard(old or "")
    assert desk._find_app("notepad"), "the Start menu can be read"


@pytest.mark.parametrize("_again", range(4))
def test_question_goes_to_two_chats_and_answers_travel(runner, desk, site, _again):
    from nyenz_agent import steps

    desk.set_clipboard("the person's own text")
    chats = [{"name": n, "url": f"{site}/chat.html?name={n}", "browser": "edge"} for n in ("One", "Two")]
    run = finish(runner, runner.add("pass", steps.chat_steps({"mode": "pass", "question": "Azolla is a small\nwater fern", "note": "Improve this:", "chats": chats})))
    assert run["saved"]["One"] == "One answer 1: I read 28 letters. The first word was Azolla. This answer arrives slowly, word by word."
    sent = "Improve this:\n\n" + run["saved"]["One"]
    assert run["saved"]["Two"].startswith("Two answer 1: I read ") and "first word was Improve" in run["saved"]["Two"]
    assert abs(int(run["saved"]["Two"].split("read ")[1].split()[0]) - len(sent)) <= 2
    assert desk.get_clipboard() == "the person's own text"


def test_human_check_waits_and_goes_on_by_itself(runner, desk, site):
    from nyenz_agent import steps
    from nyenz_agent.desktop.win import P_NAME, T_CHECK, _uia

    run_id = runner.add("check", steps.chat_steps({"mode": "same", "question": "hello there", "chats": [
        {"name": "Guard", "url": f"{site}/chat.html?name=Guard&check=1", "browser": "edge"}]}))
    wait_for(lambda: runner.items[run_id]["status"] == "needs_you", 90)
    picture("human-check")
    time.sleep(4)
    assert runner.items[run_id]["ask"]["kind"] == "check", "it stays and waits, it never clicks the box itself"
    win = next(w for w in desk.windows() if w.title.startswith("Just a moment"))
    box = next(e for e in desk._find(win.hwnd, (T_CHECK,)))  # this test plays the person
    _, mod = _uia()
    box.GetCurrentPattern(10015).QueryInterface(mod.IUIAutomationTogglePattern).Toggle()
    assert P_NAME
    wait_for(lambda: runner.items[run_id]["status"] != "needs_you", 20)
    run = finish(runner, run_id)
    assert run["saved"]["Guard"].startswith("Guard answer 1: I read 11 letters")


def test_popup_is_closed_and_the_copy_button_is_used(runner, desk, site):
    from nyenz_agent import steps

    desk.set_clipboard("the person's own text")
    run = finish(runner, runner.add("copy", steps.chat_steps({"mode": "same", "question": "hello there", "chats": [
        {"name": "Copy", "url": f"{site}/chat.html?name=Copy&copy=1&popup=1", "browser": "edge"}]})))
    log = [x["text"] for x in run["log"]]
    assert 'Closed a pop-up with "Not now"' in log and any("own \"Copy\" button" in x for x in log), log
    assert run["saved"]["Copy"].startswith("**Copy answer 1") and "let fern = 1;" in run["saved"]["Copy"]
    assert desk.get_clipboard() == "the person's own text"


def test_button_by_name_and_enter_that_does_nothing(runner, desk, site):
    """The shop's search box ignores Enter, so the Search button must be pressed instead."""
    run = finish(runner, runner.add("button", [
        {"kind": "open", "what": f"{site}/shop.html", "browser": "edge", "window": "Shop"}, {"kind": "button", "what": "Cart", "window": "Shop"},
        {"kind": "button", "what": "Newsletter", "window": "Shop", "optional": True}, {"kind": "press", "keys": "shift+tab", "window": "Shop"},
        {"kind": "press", "keys": "shift+tab", "window": "Shop"}, {"kind": "do", "text": "type azolla and press enter"}]))
    picture("search")
    wait_for(lambda: any(w.title.startswith("Results azolla") for w in desk.windows()), 10)
    assert any("Newsletter wasn't there" in x["text"] for x in run["log"])


def test_a_job_shown_once_is_done_again(runner, desk, site):
    """The person's own mouse and keys are played without the agent's mark, so the watcher takes them for the person's."""
    import ctypes

    from nyenz_agent import steps
    from nyenz_agent.learn import Recorder

    user32 = ctypes.windll.user32
    finish(runner, runner.add("shown", [{"kind": "open", "what": f"{site}/shop.html", "browser": "edge", "window": "Shop"}]))
    win = next(w for w in desk.windows() if w.title.startswith("Test shop"))
    desk.focus(win.hwnd)

    def click(name):
        c = next(c for c in desk.controls(win.hwnd) if c["name"] == name)
        user32.SetCursorPos(c["x"] + c["w"] // 2, c["y"] + c["h"] // 2)
        time.sleep(0.2)
        user32.mouse_event(2, 0, 0, 0, 0)
        time.sleep(0.1)
        user32.mouse_event(4, 0, 0, 0, 0)
        time.sleep(1.2)

    rec = Recorder(desk).start()
    assert rec.error == ""
    time.sleep(0.5)
    click("Search products")
    for letter in "FERN":
        user32.keybd_event(ord(letter), 0, 0, 0)
        user32.keybd_event(ord(letter), 0, 2, 0)
        time.sleep(0.15)
    time.sleep(0.5)
    click("Search")
    got = steps.clean(rec.stop())
    print(got)
    assert [s["kind"] for s in got] == ["open", "type", "button"], got
    assert got[1]["text"].lower() == "fern" and got[1]["what"] == "Search products" and got[2]["what"] == "Search"
    assert got[0]["browser"] == "edge" and got[0]["what"].endswith("/shop.html")
    user32.SetCursorPos(5, 5)
    finish(runner, runner.add("shown-again", got))
    picture("learned")
    assert sum(w.title.lower().startswith("results fern") for w in desk.windows()) == 2, "the person's window and the agent's own"


class Hands:
    """The person's own mouse and keys, without the agent's mark."""

    def __init__(self, desk, title):
        import ctypes

        self.u, self.desk = ctypes.windll.user32, desk
        self.win = next(w for w in desk.windows() if w.title.startswith(title))
        desk.focus(self.win.hwnd)

    def at(self, x, y, button="left"):
        self.u.SetCursorPos(x, y)
        time.sleep(0.4)
        down, up = (2, 4) if button == "left" else (8, 16)
        self.u.mouse_event(down, 0, 0, 0, 0)
        time.sleep(0.12)
        self.u.mouse_event(up, 0, 0, 0, 0)
        time.sleep(1.3)

    def click(self, name, last=False, button="left"):
        same = [c for c in self.desk.controls(self.win.hwnd) if c["name"].startswith(name)]
        assert same, (name, [c["name"] for c in self.desk.controls(self.win.hwnd)])
        c = max(same, key=lambda c: c["y"]) if last else min(same, key=lambda c: c["y"])
        self.at(c["x"] + c["w"] // 2, c["y"] + c["h"] // 2, button)

    def keys(self, *codes):
        for code in codes:
            self.u.keybd_event(code, 0, 0, 0)
            time.sleep(0.06)
        for code in reversed(codes):
            self.u.keybd_event(code, 0, 2, 0)
        time.sleep(0.25)


def test_hi_wait_copy_paste_in_one_chat_is_understood(runner, desk, site):
    """His own test: write hi, wait, copy the answer, paste it in the same chat, wait. With another model, and a button without a name."""
    from nyenz_agent import steps
    from nyenz_agent.learn import Recorder

    finish(runner, runner.add("hi", [{"kind": "open", "what": f"{site}/claude.html", "browser": "edge", "window": "C"}]))
    me = Hands(desk, "Claude test")
    box = "Write your prompt to Claude"
    rec = Recorder(desk).start()
    time.sleep(0.6)
    me.click("Sonnet 5.6")
    me.click("More models")
    me.click("Opus 5.6")
    me.click(box)
    me.keys(ord("H"))
    me.keys(ord("I"))
    time.sleep(0.5)
    me.keys(13)
    time.sleep(4)
    picture("hi-answered")
    me.click("Copy", last=True)
    assert desk.get_clipboard() == "Hi bb! What are you working on today?"
    me.click(box)
    me.keys(17, ord("V"))
    time.sleep(0.6)
    me.keys(13)
    time.sleep(5)
    page = desk.page_box(me.win.hwnd)
    me.at(page[0] + page[2] - 35, page[1] + 35)  # the button that is only a drawing
    got = steps.clean(rec.stop())
    print(ascii([{k: v for k, v in s.items() if k != "spot"} for s in got]))
    kinds = [s["kind"] for s in got]
    assert kinds == ["open", "model", "send", "read", "send", "button", "read"] or kinds == ["open", "model", "send", "read", "send", "read", "button"], kinds
    sends = [s["text"] for s in got if s["kind"] == "send"]
    first = next(s["save"] for s in got if s["kind"] == "read")
    assert sends[0].lower() == "hi" and sends[1] == "{{" + first + "}}", sends
    assert (got[1]["model"], got[1]["effort"]) == ("Opus 5.6", "High")
    assert next(s for s in got if s["kind"] == "button")["spot"]["pic"]
    me.u.SetCursorPos(5, 5)
    spot = next(s for s in got if s["kind"] == "button")["spot"]
    print({k: v for k, v in spot.items() if k != "pic"}, desk.window(me.win.hwnd), desk.find_picture(me.win.hwnd, spot), spot["pic"])
    run = finish(runner, runner.add("hi-again", got))
    log = [x["text"] for x in run["log"]]
    assert run["saved"][first] == "Hi bb! What are you working on today?", log
    assert f"{first} 2" in run["saved"] and run["saved"][f"{first} 2"].startswith("Number 2 with Opus 5.6: you sent 37 letters"), run["saved"]
    assert "Changed the model to Opus 5.6" in log and "Found the button by its look" in log, log
    assert sum(w.title.startswith("Panel opened") for w in desk.windows()) == 2


def test_my_own_message_and_right_click_paste(runner, desk, site):
    from nyenz_agent import steps
    from nyenz_agent.learn import Recorder

    finish(runner, runner.add("own", [{"kind": "open", "what": f"{site}/claude.html", "browser": "edge", "window": "C"}]))
    me = Hands(desk, "Claude test")
    box = "Write your prompt to Claude"
    rec = Recorder(desk).start()
    time.sleep(0.6)
    me.click(box)
    me.keys(ord("O"))
    me.keys(ord("K"))
    time.sleep(0.5)
    me.keys(13)
    time.sleep(4)
    page = desk.page_box(me.win.hwnd)
    me.u.SetCursorPos(page[0] + page[2] - 130, page[1] + 45)  # over my own message: its Copy button shows
    time.sleep(0.8)
    me.click("Copy")
    me.click(box, button="right")
    picture("right-click")
    menu = next(((c["x"], c["y"], c["w"], c["h"]) for w in [*desk.windows(), desk.foreground()] if w for c in desk.controls(w.hwnd)
                 if c["name"].startswith("Paste")), None)
    if menu:
        me.at(menu[0] + menu[2] // 2, menu[1] + menu[3] // 2)
    else:  # this Edge draws its menu out of reach of a test: the keyboard does it
        me.keys(27)
        me.click(box)
        me.keys(17, ord("V"))
    time.sleep(0.5)
    me.keys(13)
    time.sleep(4)
    got = steps.clean(rec.stop())
    print(bool(menu), ascii(got))
    me.u.SetCursorPos(5, 5)
    kinds = [s["kind"] for s in got]
    assert "me" not in kinds and any(s.get("what") == "mine" for s in got), got
    assert [s["text"] for s in got if s["kind"] == "send"][1] == "{{My message}}", got


def test_signing_in_and_changing_accounts_on_a_real_page(runner, desk, site):
    """A test site with a corner menu, a Google button and Google's list, in real Edge."""
    one, two = (runner.accounts.save({"name": n, "site": "other", "url": f"{site}/login.html", "email": e, "browser": "edge"})
                for n, e in (("First", "first@example.com"), ("Second", "second@example.com")))
    run = finish(runner, runner.add("accounts", [{"kind": "signin", "account": one["id"], "window": "A"}, {"kind": "signin", "account": two["id"], "window": "A"}]))
    log = [x["text"] for x in run["log"]]
    assert "First is signed in" in log and "Signed out of First" in log and "Second is signed in" in log, log
    win = desk.foreground()
    assert "Hello second" in desk.page_text(win.hwnd)
    picture("accounts")


def test_files_the_side_panel_and_a_download(runner, desk, site, home, monkeypatch):
    from nyenz_agent import steps

    monkeypatch.setattr(steps, "user_folder", lambda name: home if name == "Documents" else Path.home() / "Downloads")
    given = home / "farm plan.txt"
    given.parent.mkdir(parents=True, exist_ok=True)
    given.write_text("azolla pond")
    desk.set_clipboard("the person's own text")
    run = finish(runner, runner.add("files", [
        {"kind": "open", "what": f"{site}/chat.html?name=Files&copy=1&panel=1", "browser": "edge", "window": "F"}, {"kind": "attach", "what": str(given), "window": "F"},
        {"kind": "send", "text": "make a page", "window": "F"}, {"kind": "read", "window": "F", "take": "panel", "save": "Page"},
        {"kind": "download", "what": "Download file", "window": "F", "save": "Table"}, {"kind": "tofile", "what": "page.html", "text": "{{Page}}"}]))
    win = desk.foreground()
    assert "farm plan.txt, 11 bytes" in desk.page_text(win.hwnd), "the file itself arrived, not only its name"
    assert run["saved"]["Page"] == "<html>the artifact</html>" and Path(run["saved"]["Table"]).read_text() == "one,two"
    assert (home / "Nyenz Automation Agent" / "page.html").read_text() == "<html>the artifact</html>"
    assert desk.get_clipboard() == "the person's own text"


def test_two_tasks_share_the_screen(runner, desk, site):
    """The second task types in Notepad while the first waits for its chat. Both windows cover each other."""
    from nyenz_agent import steps

    first = runner.add("waits", steps.chat_steps({"mode": "same", "question": "slow please", "chats": [
        {"name": "Slow", "url": f"{site}/chat.html?name=Slow&slow=1", "browser": "edge"}]}))
    second = runner.add("meanwhile", [{"kind": "open", "what": f"{site}/shop.html", "browser": "edge", "window": "Shop", "slot": "full"},
                                      {"kind": "type", "what": "Search products", "text": "fern", "window": "Shop"},
                                      {"kind": "button", "what": "Search", "window": "Shop"}])
    wait_for(lambda: runner.items[second]["status"] not in {"queued", "running"}, 90)
    assert runner.items[second]["status"] == "done", [x["text"] for x in runner.items[second]["log"]]
    assert runner.items[first]["status"] == "running", "the first one was still waiting"
    run = finish(runner, first)
    assert "The first word was slow. This answer arrives slowly, word by word." in run["saved"]["Slow"]
    print([x["text"] for x in run["log"]])


def test_a_button_is_pressed_without_the_mouse(runner, desk, site):
    run_id = runner.add("quiet", [{"kind": "open", "what": f"{site}/shop.html", "browser": "edge", "window": "Shop"}, {"kind": "wait", "seconds": 3},
                                  {"kind": "button", "what": "Cart", "window": "Shop"}])
    wait_for(lambda: runner.items[run_id]["at"] == 1, 60)
    runner.person_idle = lambda: 0.0  # the person keeps using the mouse
    where = desk.pointer()
    run = finish(runner, run_id)
    assert desk.pointer() == where and any("without your mouse" in x["text"] for x in run["log"]), [x["text"] for x in run["log"]]
    assert any("The cart is open" in desk.page_text(w.hwnd) for w in desk.windows() if w.title.startswith("Test shop"))


def test_the_laptop_is_read(desk):
    from nyenz_agent.laptop import Laptop, space

    lap = Laptop()
    lap.look()
    time.sleep(1)
    started = time.monotonic()
    now = lap.look()
    print(round(time.monotonic() - started, 2), "s", {k: v for k, v in now.items() if k != "programs"}, now["programs"][:5], space())
    assert any(g["name"] == "Microsoft Edge" for g in now["programs"]) and time.monotonic() - started < 2


def test_browser_opens_without_an_address_and_profiles_are_read(runner, desk):
    edge = next(b for b in desk.browsers() if b["id"] == "edge")
    print(edge)
    run = finish(runner, runner.add("profiles", [{"kind": "open", "what": "", "browser": "edge", "profile": "", "slot": "auto-left"},
                                                 {"kind": "do", "text": "how many edge profiles do I have"}]))
    assert "profile" in run["saved"]["Result"]


def test_notepad_paste_and_copy(runner, desk):
    text = "Shopping:\nmilk, bread, eggs"
    run = finish(runner, runner.add("notepad", [{"kind": "open", "what": "notepad", "window": "Notes", "slot": "left"},
                                                {"kind": "paste", "window": "Notes", "text": text},
                                                {"kind": "wait", "seconds": 1}, {"kind": "copy", "window": "Notes", "what": "all", "save": "Back"}]))
    assert run["saved"]["Back"].strip() == text


def test_simple_command_types_key_by_key(runner, desk):
    finish(runner, runner.add("open", [{"kind": "do", "text": "open notepad"}]))
    time.sleep(1)
    finish(runner, runner.add("type", [{"kind": "do", "text": "press ctrl+end"}, {"kind": "do", "text": "type hello from the agent"}]))
    front = desk.foreground()
    assert "hello from the agent" in desk.page_text(front.hwnd) + "".join(b.value for b in desk.boxes(front.hwnd))


def test_esc_twice_stops_a_task(runner):
    import ctypes

    run_id = runner.add("stop", [{"kind": "wait", "seconds": 600}])
    wait_for(lambda: runner.current == run_id and runner.monitor, 20)
    assert runner.input_warning == ""
    time.sleep(1)
    for _ in range(2):  # an untagged Esc: as if from the person
        ctypes.windll.user32.keybd_event(0x1B, 0, 0, 0)
        ctypes.windll.user32.keybd_event(0x1B, 0, 2, 0)
        time.sleep(0.15)
    finish(runner, run_id, "stopped", 20)


@pytest.mark.skipif(not os.environ.get("CI_MODELS"), reason="the model is not here")
def test_the_real_small_model_uses_a_real_page(runner, desk, site):
    """The smallest model, on the processor, in real Edge."""
    finish(runner, runner.add("shop", [{"kind": "open", "what": f"{site}/shop.html", "browser": "edge", "window": "Shop"}]))
    run_id = runner.add("ai", [{"kind": "do", "text": "Go to the settings of this shop"}])
    wait_for(lambda: any(w.title.startswith("Settings open") for w in desk.windows()) or runner.items[run_id]["status"] in {"failed", "needs_you", "done"}, 240)
    picture("ai-settings")
    print([x["text"] for x in runner.items[run_id]["log"]])
    assert any(w.title.startswith("Settings open") for w in desk.windows())


@pytest.mark.skipif(not os.environ.get("CI_MODELS"), reason="the model is not here")
def test_speed_test_with_the_real_model(runner):
    from nyenz_agent import speedtest

    result = speedtest.run(runner.brains.local)
    print(result)
    assert result["error"] == "" and result["right"] >= 3


def test_spoken_words_are_written_down(home, tmp_path):
    """Windows' own voice says a sentence, the real speech model writes it, through the app's own small program."""
    import subprocess

    from nyenz_agent.voice import Voice

    v = Voice()
    assert v.here(), "the speech model was not downloaded for this test"
    wav = tmp_path / "said.wav"
    subprocess.run(["powershell", "-NoProfile", "-File", str(Path(__file__).parent.parent / "packaging" / "speak.ps1"), str(wav)], check=True, timeout=60)
    began = time.monotonic()
    text = v.words(wav, tmp_path)
    print(round(time.monotonic() - began, 1), "s", text)
    assert "notepad" in text.lower() and "milk" in text.lower() and "ChatGPT" in text


def test_no_microphone_is_said_in_plain_words(home):
    import sounddevice as sd

    from nyenz_agent.voice import Voice

    if any(d["max_input_channels"] for d in sd.query_devices()):
        pytest.skip("this computer has a microphone")
    v = Voice()
    v.start()
    wait_for(lambda: v.state == "idle")
    print(v.error)
    assert "microphone" in v.error


def test_work_in_the_background_with_edge(runner, desk, site, tmp_path, monkeypatch):
    """Edge with the add-on works on a chat while the person writes in Notepad. The mouse, the keyboard and the copied text stay the person's."""
    import subprocess

    from nyenz_agent import browsers

    real = next(b for b in browsers.scan() if b["id"] == "edge")
    runner.bridge.start()
    start = tmp_path / "edge.cmd"
    start.write_text(f'@start "" "{real["exe"]}" --user-data-dir="{tmp_path}\\profile" --no-first-run --load-extension="{runner.bridge.folder()}" '
                     "--disable-features=DisableLoadExtensionCommandLineSwitch,msEdgeSidebarV2 %*\n")
    monkeypatch.setattr(desk, "browsers", lambda: [{"id": "edge", "name": "Edge", "exe": str(start), "profiles": []}])
    subprocess.Popen([str(start), "about:blank"], shell=True)
    try:
        wait_for(lambda: runner.bridge.clients, 45)
    except AssertionError:
        pytest.skip("this Edge takes no add-on from its command line")
    wait_for(lambda: any("about:blank" in w.title.lower() or w.exe == "msedge.exe" for w in desk.windows()), 20)
    note = desk.open("notepad")
    desk.focus(note.hwnd)
    desk.set_clipboard("the person's own text")
    where = desk.pointer()
    run_id = runner.add("back", [
        {"kind": "open", "what": f"{site}/claude.html", "window": "C"}, {"kind": "model", "window": "C", "model": "Haiku 5.5", "effort": "Low"},
        {"kind": "send", "window": "C", "text": "hi"}, {"kind": "read", "window": "C", "save": "One"}, {"kind": "send", "window": "C", "text": "{{One}}"},
        {"kind": "read", "window": "C", "save": "Two"}], background=True)
    wait_for(lambda: runner.items[run_id]["at"] >= 3, 90)
    picture("background")
    front = desk.foreground()
    run = finish(runner, run_id)
    assert run["saved"]["Two"] == "Number 2 with Haiku 5.5: you sent 37 letters back to me."
    assert front and front.hwnd == note.hwnd, front
    assert desk.pointer() == where and desk.get_clipboard() == "the person's own text"
    print("background: done with", front.title)

"""Small parts: reading pages, choosing boxes, brains, downloads, updates, settings."""

import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from conftest import wait_for

from nyenz_agent import agent, brains, keys, local_ai, speedtest, updater
from nyenz_agent.desktop.base import Box, Win, pick_chat_box, slot_rect
from nyenz_agent.freefall.commands import Command, parse_all
from nyenz_agent.reading import AnswerWatch, extract_answer, human_check, is_stop_button, limit_message
from nyenz_agent.store import Settings


# ---------------------------------------------------------------- reading
def test_human_check():
    assert human_check("Just a moment...", "")
    assert human_check("chat", "Verify you are human by completing the action below.")
    assert human_check("chat", "Please confirm you\u2019re human")
    assert human_check("chat", "", ["Widget containing a Cloudflare security challenge"])
    assert not human_check("My chat", "How do CAPTCHAs work? They verify you are human. " + "long answer " * 300)
    assert not human_check("ChatGPT", "What can I help with?", ["Send", "Stop generating"])


def test_extract_answer():
    before = "Menu\nHello\nMessage\nChats can make mistakes."
    after = "Menu\nHello\nWhat is azolla?\nCopy\nIt is a fern.\nIt floats.\nCopy\nRetry\nMessage\nChats can make mistakes."
    assert extract_answer(before, after, "What is azolla?") == "It is a fern.\nIt floats."
    assert extract_answer(before, before, "What is azolla?") == ""
    twice = after.replace("Message\nChats", "What is azolla?\nSecond answer\nMessage\nChats")
    assert extract_answer(after, twice, "What is azolla?") == "Second answer"
    many = "Line one\n\nline two"
    assert extract_answer("A\nZ", "A\nLine one\nline two\nreply\nZ", many) == "reply"
    assert extract_answer("A\nB\nZ", "A\nB\nonly the reply\nZ", "not repeated on the page") == "only the reply"


def test_answer_is_done_only_when_quiet_and_no_stop_button():
    w = AnswerWatch("A", "q", quiet=4)
    assert not w.feed("A\nq", False, 0)
    assert not w.feed("A\nq\nhalf", True, 1)
    assert not w.feed("A\nq\nhalf", True, 9), "the Stop button still shows"
    assert not w.feed("A\nq\nhalf and more", False, 10)
    assert not w.feed("A\nq\nhalf and more", False, 13)
    assert w.feed("A\nq\nhalf and more", False, 14.1) and w.answer == "half and more"


def test_words():
    assert is_stop_button("Stop generating") and is_stop_button("Stop") and not is_stop_button("Stopwatch app")
    assert limit_message("You\u2019ve hit your message limit") and not limit_message("The speed limit is 50")


def test_chat_box_choice():
    win = Win(1, "", "brave.exe", 0, 0, 1000, 800)
    address, search, message = Box(100, 50, 700, 30, "Address and search bar"), Box(20, 200, 200, 30, "Search chats"), Box(300, 700, 600, 50, "Message")
    assert pick_chat_box([address, search, message], win) is message
    assert pick_chat_box([address], win) is None
    assert pick_chat_box([Box(300, 500, 400, 40, "Password", password=True)], win) is None


def test_slots():
    assert slot_rect("left", (0, 0, 1001, 700)) == (0, 0, 500, 700)
    assert slot_rect("grid:4/4", (0, 0, 1000, 800)) == (500, 400, 500, 400)
    assert slot_rect("grid:6/6", (0, 0, 900, 800)) == (600, 400, 300, 400)
    assert slot_rect("as_is", (0, 0, 1, 1)) is None


# ---------------------------------------------------------------- brains
def look(controls):
    return speedtest._screen(controls, "x")[0]


def test_small_model_can_only_name_real_controls():
    rules = agent.grammar(look(speedtest.CHAT))
    assert 'pressable ::= "1" | "2" | "3"' in rules and 'box ::= "2"' in rules and '"click "' not in rules
    assert "pressable" not in agent.grammar(None)


def test_speed_test_counts_right_answers():
    class Good:
        local, id, name = True, "local", "x"
        said = iter(["ready", "press #4", 'type #1 "red shoes"', "press #2", "click 890 180", "click 400 890"])

        def ask(self, *_a, **_k):
            return brains.Reply(next(self.said), 1.0)

    result = speedtest.run(Good())
    assert result["right"] == 5, result["rows"]
    assert result["average"] == 1.0


def server(handler):
    httpd = HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_port}"


def test_brain_errors_are_plain_and_the_next_brain_is_used(home, monkeypatch):
    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(429 if self.path == "/full" else 401)
            self.end_headers()

        def log_message(self, *_a):
            pass

    httpd, url = server(H)
    monkeypatch.setitem(brains.ONLINE["gemini"], "url", url + "/full")
    monkeypatch.setitem(brains.ONLINE["openrouter"], "url", url + "/key")
    keys.save("gemini", "k" * 30)
    keys.save("openrouter", "k" * 30)
    s = Settings()
    s.set("online_ok", True)

    class Local:
        local, id, name = True, "local", "Laptop"

        def ready(self):
            return ""

        def ask(self, *_a):
            return brains.Reply("done", 1)

    b = brains.Brains(s, None)
    b.local = Local()
    told = []
    reply, used = b.ask(lambda _b: ("s", "u", ""), told.append)
    assert used.name == "Laptop" and "free limit" in told[0] and "key" in told[1]
    assert b.online["gemini"].ready(), "a brain at its limit rests"
    s.set("online_ok", False)
    assert [x.id for x in b.order()] == ["local"], "nothing goes online without the person's yes"
    httpd.shutdown()


def test_keys_are_checked():
    with pytest.raises(ValueError):
        keys.save("gemini", "short")
    keys.save("gemini", "a" * 39)
    assert keys.load("gemini") == "a" * 39
    keys.save("gemini", "")
    assert keys.load("gemini") == ""


def test_graphics_list():
    text = "Available devices:\n  Vulkan0: Intel(R) Iris(R) Xe Graphics (8053 MiB, 7300 MiB free)\n"
    assert local_ai.parse_devices(text) == [{"id": "Vulkan0", "name": "Intel(R) Iris(R) Xe Graphics"}]
    assert local_ai.parse_devices("Available devices:\n") == []


def test_download_goes_on_after_a_cut_and_checks_the_file(tmp_path):
    data = bytes(range(256)) * 4000
    calls = []

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
            calls.append(start)
            self.send_response(206 if start else 200)
            self.send_header("Content-Length", str(len(data) - start))
            self.end_headers()
            self.wfile.write(data[start:start + (600_000 if len(calls) == 1 else len(data))])  # the first try is cut off

        def log_message(self, *_a):
            pass

    httpd, url = server(H)
    target = tmp_path / "m.gguf"
    local_ai.fetch(url, target, len(data), hashlib.sha256(data).hexdigest(), lambda _n: None, lambda: False)
    assert target.read_bytes() == data and calls[0] == 0 and calls[1] > 0
    with pytest.raises(brains.BrainError, match="damaged"):
        local_ai.fetch(url, tmp_path / "bad", len(data), "0" * 64, lambda _n: None, lambda: False)
    assert not (tmp_path / "bad").exists()
    httpd.shutdown()


# ---------------------------------------------------------------- updates
def release_server(tag, setup=b"new installer", sha=None):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            name = f"FanOut-Setup-{tag[1:]}.exe"
            base = f"http://127.0.0.1:{self.server.server_port}/"
            body = {"/api": json.dumps({"tag_name": tag, "body": "notes", "assets": [
                {"name": n, "browser_download_url": base + n} for n in (name, name + ".sha256")]}).encode(),
                    "/" + name: setup, f"/{name}.sha256": (sha or hashlib.sha256(setup).hexdigest()).encode()}[self.path]
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_a):
            pass

    return server(H)


def test_update_is_found_and_checked():
    httpd, url = release_server("v9.1.0")
    release = updater.check("1.0.0", url + "/api")
    assert release.version == "9.1.0"
    assert updater.download(release).read_bytes() == b"new installer"
    assert updater.check("9.1.0", url + "/api") is None
    httpd.shutdown()
    assert updater.check("1.0.0", url + "/api") is None, "offline is silent"


def test_damaged_update_is_refused():
    httpd, url = release_server("v9.1.0", sha="0" * 64)
    with pytest.raises(updater.UpdateError, match="Nothing was changed"):
        updater.download(updater.check("1.0.0", url + "/api"))
    httpd.shutdown()


# ---------------------------------------------------------------- settings
def test_settings_survive_bad_values_and_newer_versions(home):
    home.mkdir(parents=True)
    (home / "settings.json").write_text(json.dumps({"theme": "pink", "park_minutes": 30, "from_the_future": 1}))
    s = Settings()
    assert s["theme"] == "dispatch" and s["park_minutes"] == 30
    s.set("calm", True)
    assert json.loads((home / "settings.json").read_text())["from_the_future"] == 1
    with pytest.raises(ValueError):
        s.set("theme", "pink")
    (home / "settings.json").write_text("{broken")
    assert Settings()["theme"] == "dispatch" and list(home.glob("settings.damaged-*"))


def test_grid_answers_become_screen_points():
    cmd = parse_all("click 500 500", width=800, height=600, space="norm1000")[0]
    assert isinstance(cmd, Command) and (cmd.args["x"], cmd.args["y"]) == (400, 300)


def test_window_always_fits_the_screen():
    from nyenz_agent.desktop.base import fit_rect

    area = (0, 0, 1024, 720)
    assert fit_rect((112, 105, 964, 678), area) == (60, 42, 964, 678)  # it hung off the right and the bottom
    assert fit_rect((10, 10, 500, 600), area) == (10, 10, 500, 600)  # already fine: left alone
    assert fit_rect((-50, -20, 1500, 900), area) == (0, 0, 1024, 720)
    assert fit_rect((900, 0, 424, 620), area, centre=True) == (300, 50, 424, 620)
    assert fit_rect((0, 0, 500, 500), (-1366, 0, 1366, 728)) == (-500, 0, 500, 500)  # a second screen on the left


def test_the_window_asks_for_news_cheaply(tmp_path, monkeypatch):
    from fakes import FakeDesktop

    from nyenz_agent.api import Api

    monkeypatch.setenv("NYENZ_AGENT_HOME", str(tmp_path))
    desk = FakeDesktop()
    api = Api(desk, watch_input=False)
    try:
        first = api.poll("", "desk")
        assert first["stamp"] and first["desk"]["screen"] and first["full"] is None
        assert api.poll(first["stamp"], "desk") == {"ok": True, "same": True}
        api.set("calm", True)
        second = api.poll(first["stamp"], "desk")
        assert second["settings"]["calm"] is True and second["stamp"] != first["stamp"]

        def never(*_a):
            raise AssertionError("nothing may be read while nobody looks")

        monkeypatch.setattr(api, "_state", never)
        api._unseen = lambda: True
        assert api.poll(second["stamp"], "desk") == {"ok": True, "hidden": True, "same": True}
        monkeypatch.undo()
        assert api.poll("", "desk")["stamp"]  # started beside the clock: the screens can still begin
    finally:
        api._close()


def test_keys_are_unlocked_only_when_they_change(tmp_path, monkeypatch):
    monkeypatch.setenv("NYENZ_AGENT_HOME", str(tmp_path))
    name = next(iter(keys.NAMES))
    assert keys.load(name) == ""
    keys.save(name, "first-key-123456")
    assert keys.load(name) == "first-key-123456"
    reads, real = [], keys.read_json
    monkeypatch.setattr(keys, "read_json", lambda *a: reads.append(1) or real(*a))
    assert keys.load(name) == "first-key-123456" and not reads
    keys.save(name, "other-key-1234567")
    assert keys.load(name) == "other-key-1234567"
    keys.save(name, "")
    assert keys.load(name) == ""


def test_popup_buttons_are_only_harmless_ones():
    from nyenz_agent.care import popup_button, wanted

    win = Win(1, "t", "brave.exe", 0, 0, 1000, 800)
    b = lambda name, y=300: {"name": name, "x": 1, "y": y, "w": 9, "h": 9, "enabled": True, "type": 50000}  # noqa: E731
    for name in ("Accept all", "Send", "Close", "Later on", "Delete", "OK", "Allow", "Log in"):
        assert popup_button([b(name)], win) is None, name
    assert popup_button([b("Accept all"), b("Reject all")], win)["name"] == "Reject all"
    assert popup_button([b("Close", 5), b("Restore pages?"), b("Close", 120)], win)["y"] == 120
    assert wanted("If a pop-up asks to save the password, press Never. Then press Send.") == ["never"]
    assert wanted("If it asks for a tour, do not press Start") == []


def test_profile_commands_are_understood():
    from nyenz_agent.browsers import understand

    here = [{"id": "brave", "name": "Brave", "exe": "b", "profiles": [{"folder": "Default", "name": "Claude"}, {"folder": "Profile 1", "name": "GPT work"}]}]
    names = lambda t: [p["name"] for p in (understand(t, here) or {}).get("profiles", [])]  # noqa: E731
    assert names("open brave claude") == ["Claude"] and names("Open the GPT profile") == ["GPT work"]
    assert names("open 2 brave profiles") == names("open every brave profile.") == ["Claude", "GPT work"]
    assert understand("open brave claude at gemini", here)["url"] == "https://gemini.google.com/app"
    for other in ("open brave", "open notepad", "write about brave people", "open brave and search for shoes"):
        assert understand(other, here) is None, other
    assert understand("open notepad", []) is None


def test_copied_answers_are_compared():
    from nyenz_agent.reading import code_only, same_answer

    assert same_answer("# Azolla\n* It is a **small** [fern](https://x.example/a/b)", "Azolla\nIt is a small fern")
    assert not same_answer("What is azolla?", "Azolla\nIt is a small fern that floats on water") and not same_answer("", "x")
    assert code_only("Hi\n```js\nlet a = 1;\n```\nand\n```\nb\n```") == "let a = 1;\n\nb" and code_only("none") == ""


def test_places_on_the_screen():
    area = (0, 0, 1200, 900)
    assert slot_rect("bottom-right", area) == (600, 450, 600, 450) and slot_rect("third-2", area) == (400, 0, 400, 900)
    half = [slot_rect(f"grid:{n}/5@right", area) for n in range(1, 6)]
    assert half[0] == (600, 0, 300, 300) and half[4] == (600, 600, 600, 300), "five in one half, nothing left empty"


def test_reset_times_are_read():
    import datetime as dt

    from nyenz_agent.accounts import reset_time

    now = dt.datetime(2026, 12, 25, 10, 41).timestamp()
    told = lambda t: (lambda r: r and dt.datetime.fromtimestamp(r).strftime("%d %H:%M"))(reset_time(t, now))  # noqa: E731
    for text, wanted in {
        "5-hour limit reached - resets 3 PM": "25 15:00", "You've reached your weekly limit. It resets Monday at 9:00 AM.": "28 09:00",
        "You have reached your message limit until 4 PM.": "25 16:00", "Please try again after 5:32 PM.": "25 17:32", "Try again in 2 hours 15 minutes": "25 12:56",
        "limit reached \u2219 resets 1am": "26 01:00", "resets Dec 28 at 1 PM": "28 13:00", "resets 14:30": "25 14:30", "It resets tomorrow at 7 AM": "26 07:00",
        "Please try again later.": None, "You used 3 of 10": None,
    }.items():
        assert told(text) == wanted, text


def test_limit_notices_are_seen():
    from nyenz_agent.reading import new_limit

    for text in ("5-hour limit reached - resets 3 PM", "You've reached your weekly limit. It resets Monday.", "You've reached our limit of messages."):
        assert limit_message(text) == text
    assert new_limit("old\nMessage limit reached", "old\nMessage limit reached\nhello") == ""


def test_the_laptop_in_plain_words():
    import psutil

    from nyenz_agent.laptop import Laptop, friendly, space, verdict

    now = Laptop().look()
    assert 0 <= now["memory"] <= 100 and now["programs"] and now["word"] and any(g["mine"] for g in Laptop().look()["programs"]) in (True, False)
    assert now["memory_total"] == psutil.virtual_memory().total
    full = {"cpu": 10, "memory": 95, "graphics": 3, "disk_free": 9e10, "programs": [{"name": "Brave", "cpu": 5, "memory": 6.1e9}]}
    assert verdict(full)["tone"] == "bad" and "Brave takes the most, 6.1 GB" in verdict(full)["why"]
    assert friendly("svchost.exe") == "Windows itself" and friendly("brave.exe") == "Brave" and friendly("Blender.exe") == "Blender"
    assert {p["id"] for p in space()} == {"app", "models", "data", "logs"}


# ---------------------------------------------------------------- talking
def test_ears_know_when_you_are_done():
    from nyenz_agent.voice import Ears

    def hear(*parts):
        ears = Ears()
        for loud, seconds in parts:
            for _ in range(round(seconds * 10)):
                if what := ears.feed(loud):
                    return what, round(ears.time, 1)
        return "", 0
    assert hear((0.002, 1), (0.05, 3), (0.002, 1), (0.05, 2), (0.002, 5)) == ("done", 8.8), "a short stop in the middle is no end"
    assert hear((0.002, 20)) == ("nothing", 8.0)
    assert hear((0.03, 2), (0.15, 3), (0.03, 9))[0] == "done", "a fan or a noisy street"
    assert hear((0.1, 2), (0.004, 9))[0] == "done", "talking from the first moment"
    assert hear((0.002, 1), (0.05, 200)) == ("done", 90.0)


def test_heard_words_are_tidied():
    from nyenz_agent.voice import tidy

    assert tidy([" Ask chat GPT ", "[BLANK_AUDIO]", " what azolla is. (music)"]) == "Ask ChatGPT what azolla is."
    assert tidy(["[BLANK_AUDIO]"]) == ""


def test_listening_from_start_to_words(home, monkeypatch):
    import math
    from array import array

    from nyenz_agent import voice

    v = voice.Voice()
    with pytest.raises(ValueError, match="Download"):
        v.start()
    monkeypatch.setattr(v, "here", lambda: True)
    tone = array("h", (int(6000 * math.sin(i / 5)) for i in range(1600))).tobytes()

    def talk(blocks):
        monkeypatch.setattr(v, "microphone", lambda: iter(blocks))
        v.start()
        wait_for(lambda: v.state == "idle")

    seen = []
    monkeypatch.setattr(v, "words", lambda sound, _f: seen.append(sound) or "open Notepad")
    talk([bytes(3200)] * 5 + [tone] * 15 + [bytes(3200)] * 30)
    assert (v.text, v.count, v.error) == ("open Notepad", 1, "") and not seen[0].parent.exists(), "the recording is gone"
    talk([bytes(3200)] * 100)
    assert "heard nothing" in v.error and v.count == 1
    monkeypatch.setattr(v, "words", lambda *_a: "")
    talk([tone] * 15 + [bytes(3200)] * 30)
    assert "no words" in v.error and v.count == 1


def test_a_small_picture_is_found_again():
    import numpy as np

    from nyenz_agent.desktop.looks import find

    rng = np.random.default_rng(3)
    screen = np.full((700, 1300), 30.0, np.float32)
    for n in range(60):  # a page of different little shapes
        y, x = 10 + (n // 10) * 110, 10 + (n % 10) * 128
        screen[y : y + 40, x : x + 60] += np.kron(rng.integers(0, 2, (10, 15)) * 120.0, np.ones((4, 4)))
    want = screen[225:277, 390:474].copy()
    assert find(screen, want, (390, 225)) == (390, 225)
    assert find(np.roll(screen, 40, 0) * 0.9 + 12, want, (390, 225)) == (390, 265), "it moved down and got a little lighter"
    assert find(np.roll(screen, 300, 1), want) == (690, 225)
    assert find(np.full((700, 1300), 30.0, np.float32), want) is None and find(screen, np.full((52, 84), 30.0, np.float32)) is None
    from nyenz_agent.desktop.looks import find_spot

    beside = screen.copy()
    beside[:, 455:] = 255  # the window's edge beside the button looks different now
    assert find_spot(beside, want, (30, 26), (390, 225)) == (420, 251)
    twice = screen.copy()
    twice[600:652, 1000:1084] = want
    assert find(twice, want) is None, "two look the same: ask"


def test_model_names_are_read_from_the_page():
    from nyenz_agent.desktop.base import Box, Win
    from nyenz_agent.models import fits, model_button, split

    win, box = Win(1, "Claude", "brave.exe", 0, 0, 1366, 720), Box(443, 636, 768, 44, "Write your prompt to Claude", "")
    c = lambda name, x, y, kind=50000: {"name": name, "x": x, "y": y, "w": 100, "h": 24, "enabled": True, "type": kind}  # noqa: E731
    page = [c("Gemini or Claude for the farm", 10, 640, 50005), c("Upgrade to Pro", 700, 95), c("Send message", 1180, 650), c("Sonnet 5.6 High", 1090, 690)]
    assert model_button(page, win, box)["name"] == "Sonnet 5.6 High"
    assert model_button(page[:3], win, box) is None
    assert model_button([c("Model selector, current model is 5.2 Thinking", 300, 90)], win, box)
    assert split("Sonnet 5.6 High") == ("Sonnet 5.6", "High") and split("Model selector, current model is GPT-5") == ("GPT-5", "")
    assert fits("Sonnet 5.6 Most efficient for simpler tasks", "Sonnet 5.6") and not fits("Sonnet 5", "Sonnet 5.6") and not fits("Fable is included in Max", "Max")


def test_a_short_answer_is_told_from_the_question():
    from nyenz_agent.reading import extract_answer, same_answer

    page = "New chat\nhi\nHi bb! What are you working on today?\n2 / 2\njust now\nClaude is AI and can make mistakes."
    answer = extract_answer("New chat\nClaude is AI and can make mistakes.", page, "hi")
    assert answer == "Hi bb! What are you working on today?"
    assert same_answer("Hi bb! What are you working on today?", answer + " Regenerate it now") and not same_answer("hi", answer)

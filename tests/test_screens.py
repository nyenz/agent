"""The real screens, used like a person would, in Chrome. Skipped when there is no Chrome."""

import os
import shutil
import threading
from pathlib import Path

import pytest
from conftest import wait_for
from devserver import serve
from fakes import FakeBrain, FakeDesktop

sync = pytest.importorskip("playwright.sync_api")
CHROME = os.environ.get("CHROME") or shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chrome")
pytestmark = pytest.mark.skipif(not CHROME, reason="no Chrome here")
SHOTS = Path(os.environ["SHOTS"]) if os.environ.get("SHOTS") else None

FITS = """() => { const bad = [];
 if (document.documentElement.scrollWidth > innerWidth + 1) bad.push('page wider than the window');
 const main = document.querySelector('#main');
 if (main.scrollWidth > main.clientWidth + 1) bad.push('main area scrolls sideways');
 for (const e of document.querySelectorAll('button, input, textarea, h1, h2, h3, p')) {
   const r = e.getBoundingClientRect(); if (!r.width) continue;
   if (r.right > innerWidth + 1 && !e.closest('.tabs, .pages, .track, .answers, .mini')) bad.push('cut off: ' + (e.textContent || e.tagName).slice(0, 40)); }
 for (const e of document.querySelectorAll('body *')) {
   const s = getComputedStyle(e); if (s.textDecorationLine.includes('underline')) bad.push('underlined: ' + e.textContent.slice(0, 30)); }
 for (const e of document.querySelectorAll('select, input[type=checkbox], input[type=date], [title]'))
   if (e.tagName !== 'TITLE') bad.push('browser default: ' + e.tagName);
 return bad; }"""


@pytest.fixture
def app(home):
    from nyenz_agent.api import Api

    desk = FakeDesktop()
    api = Api(desk, watch_input=False, speed=0.05)
    api._engine.devices = [{"id": "Vulkan0", "name": "Intel(R) Iris(R) Xe Graphics"}]
    httpd = serve(0, api)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    with sync.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1180, "height": 760})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.goto(f"http://127.0.0.1:{httpd.server_port}/")
        wait_for(lambda: page.evaluate("!!window.nyenzReady"))  # not wait_for_function: the page rightly forbids eval
        yield page, api, desk
        browser.close()
        assert errors == []
    api._runner.closing = True
    api._close()
    httpd.shutdown()


def shot(page, name):
    page.wait_for_timeout(500)
    assert page.evaluate(FITS) == [], name
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(SHOTS / f"{name}.png"))


def nav(page, name):
    page.locator(".pages").get_by_role("button", name=name, exact=True).click()


def choose(page, label, option):
    page.get_by_label(label, exact=True).first.click()
    drop = page.locator(".drop")
    box = drop.bounding_box()
    size = page.viewport_size
    assert box["x"] >= 0 and box["y"] >= 0 and box["x"] + box["width"] <= size["width"] and box["y"] + box["height"] <= size["height"], "a dropdown is never cut off"
    drop.get_by_role("option", name=option).first.click()


def chats(page):
    nav(page, "Chats")
    page.locator(".seat").first.wait_for()


def test_chats_from_start_to_answers(app):
    page, api, desk = app
    shot(page, "1-desk")
    chats(page)
    page.get_by_role("button", name="Add a chat").click()
    choose(page, "Brave profile", "GE Solutions")
    page.get_by_role("button", name="Start chats").click()
    assert page.locator(".in.wrong").count() == 1
    page.get_by_label("Question", exact=True).fill("What is azolla good for?")
    shot(page, "2-chats")
    desk.on_open = lambda p: setattr(p, "check", len(desk.pages) == 2)
    assert page.locator(".toast.bad").count() == 0, "the error message leaves once the field is filled in"
    page.get_by_role("button", name="Start chats").click()
    page.get_by_text("Human check").wait_for()
    shot(page, "3-needs-you")
    desk.pages[2].check = False
    wait_for(lambda: any(r["status"] == "done" for r in api._runner.items.values()))
    page.get_by_role("tab", name="Finished").click()
    page.locator(".rail .item").first.click()
    page.locator(".answer pre").first.wait_for()
    assert page.locator(".answer").count() == 3
    shot(page, "4-answers")
    page.locator(".answer").nth(1).get_by_text("Copy", exact=True).click()
    page.get_by_text("Copied.").wait_for()
    assert desk.clip.startswith("Answer 1")
    page.get_by_text("Delete", exact=True).click()
    page.get_by_text("Bring it back").click()
    page.locator(".rail .item").first.wait_for()


def test_the_desk_shows_where_it_works(app):
    page, api, desk = app
    for name in ("ChatGPT", "Claude", "Notes"):
        desk.open(name)
    desk.place(1, "left")
    desk.place(2, "grid:2/4")
    desk.place(3, "grid:4/4")
    api._runner.add("Morning windows", [
        {"kind": "open", "what": "sheet", "window": "Sheet", "slot": "left"},
        {"kind": "wait", "seconds": 9000}, {"kind": "paste", "text": "Good morning"},
        {"kind": "press", "keys": "return"}, {"kind": "me", "message": "Check it"}])
    page.locator(".mini.here").get_by_text("Sheet").wait_for()
    page.locator(".block.now").get_by_text("9000 seconds").wait_for()
    assert page.locator(".block.done").count() == 1
    box, screen = page.locator(".mini.here").bounding_box(), page.locator(".screen").bounding_box()
    assert abs(box["width"] / screen["width"] - 0.5) < 0.02, "the small screen shows the real place and size"
    shot(page, "5-working")
    page.locator("#main").get_by_role("button", name="Stop", exact=True).click()
    page.get_by_role("tab", name="Stopped 1").wait_for()


def test_pass_along_and_each(app):
    page, api, desk = app
    chats(page)
    page.get_by_role("radio", name="A question each").click()
    assert page.get_by_label("Its question").count() == 2
    page.get_by_role("radio", name="Pass answers along").click()
    choose(page, "How many rounds", "2 rounds")
    page.get_by_text("Back to ChatGPT, 2 rounds").wait_for()
    page.get_by_label("First question").fill("Write a slogan")
    shot(page, "6-pass")
    page.get_by_role("button", name="Start chats").click()
    wait_for(lambda: any(r["status"] == "done" for r in api._runner.items.values()))
    assert len(desk.pages[1].asked) == 2


def test_ai_task_with_question(app):
    page, api, desk = app
    api._brains.local = FakeBrain(["press #1", 'say "Which colour?"', 'done "Sent"'])
    hwnd = desk.open("mail").hwnd
    desk.pages[hwnd].buttons = [("AXButton", "Send", 100, 100)]
    page.get_by_role("button", name="Do it", exact=True).click()
    assert page.locator(".in.wrong").count() == 1
    nav(page, "Settings")
    page.get_by_label("What should I do?").fill("Send the mail")
    page.get_by_label("What should I do?").press("Enter")
    page.get_by_text("May I do this?").wait_for()
    shot(page, "7-approve")
    page.get_by_role("button", name="Yes, do it").click()
    wait_for(lambda: desk.pages[hwnd].clicked == ["Send"])
    page.get_by_text("Which colour?").first.wait_for()
    answer = page.locator(".ask .in")
    answer.click()
    for n, word in enumerate(("dark ", "blue ", "please")):  # windows open and move meanwhile
        page.keyboard.type(word)
        desk.pages[hwnd].win.x = 20 * n
        page.wait_for_timeout(900)
    assert answer.input_value() == "dark blue please"
    answer.press("Enter")
    page.get_by_role("tab", name="Finished 1").wait_for()
    assert "dark blue please" in api._brains.local.seen[-1]


def test_typing_is_never_lost_while_things_change(app):
    page, api, _ = app
    box = page.get_by_label("What should I do?")
    box.click()
    for word in ("one ", "two ", "three"):
        page.keyboard.type(word)
        api._runner.add("x", [{"kind": "wait", "seconds": 1}])
        page.wait_for_timeout(900)
    nav(page, "Chats")
    assert box.input_value() == "one two three"


def test_pause_and_stop(app):
    page, api, _ = app
    page.get_by_role("button", name="Pause", exact=True).click()
    page.locator("#status").get_by_text("Paused", exact=True).wait_for()
    run_id = api._runner.add("Long wait", [{"kind": "wait", "seconds": 5000}])
    page.locator("#status").get_by_text("1 task waits").wait_for()
    page.locator("#top").get_by_role("button", name="Go on").click()
    page.locator("#main").get_by_role("button", name="Stop", exact=True).click()
    wait_for(lambda: api._runner.items[run_id]["status"] == "stopped")


def test_saved_task_is_built_kept_and_started(app):
    page, api, desk = app
    nav(page, "Saved tasks")
    page.get_by_role("button", name="New task").click()
    page.get_by_role("button", name="Save", exact=True).click()
    assert page.locator(".in.wrong").count() == 1
    page.get_by_placeholder("Example: Morning windows").fill("Notes")
    page.get_by_label("What", exact=True).fill("notepad")
    page.get_by_label("Call this window").fill("Notes")
    page.get_by_text("Add a step").click()
    page.get_by_label("Step", exact=True).nth(1).click()
    page.locator(".drop").get_by_role("option", name="Paste text").click()
    page.get_by_label("Text", exact=True).fill("milk")
    choose(page, "In which window", "Notes")
    page.get_by_role("button", name="Close", exact=True).click()
    page.get_by_text("Leave without saving?").wait_for()
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Save", exact=True).click()
    page.locator(".rail .item.on").get_by_text("Notes").wait_for()
    shot(page, "8-task")
    page.locator(".title").get_by_role("button", name="Start").click()
    wait_for(lambda: desk.pages and desk.pages[1].draft == "milk")
    nav(page, "Saved tasks")
    page.get_by_role("button", name="Delete", exact=True).click()
    page.get_by_text("Bring it back").click()
    page.locator(".rail .item").wait_for()


def test_brain_and_settings(app):
    page, api, _ = app
    from nyenz_agent.paths import data_dir
    from nyenz_agent.store import write_json

    write_json(data_dir() / "speed.json", {"tiny": {
        "key": "tiny", "brain": "x", "right": 4, "of": 5, "plain": 1.4, "picture": 13.1, "graphics": True, "error": "", "at": 1797940000}})
    nav(page, "AI brain")
    page.get_by_text("Intel(R) Iris(R) Xe Graphics").wait_for()
    shot(page, "9-brain")
    page.get_by_role("switch", name="Use online brains").click()
    wait_for(lambda: api._settings["online_ok"])
    page.locator(".lane").first.get_by_text("Asked first").wait_for()
    shot(page, "10-brain-online")
    nav(page, "Settings")
    shot(page, "11-settings")
    for name in ("Night shift", "Plum and lime"):
        page.get_by_role("button", name=name).click()
        shot(page, "12-" + name.split()[0].lower())
        nav(page, "Chats")
        page.locator(".seat").first.wait_for()
        shot(page, "13-" + name.split()[0].lower())
        nav(page, "Settings")
    assert api._settings["theme"] == "plum"


@pytest.mark.parametrize("width", [430, 700, 1000, 1500])
def test_every_page_fits(app, width):
    page, api, desk = app
    desk.open("ChatGPT")
    page.set_viewport_size({"width": width, "height": 680})
    for name in ("Desk", "Chats", "Saved tasks", "Answers", "Accounts", "AI brain", "Laptop", "Settings"):
        nav(page, name)
        shot(page, f"w{width}-{name.replace(' ', '')}")
        if name == "Chats" and width < 860:  # nothing may be squeezed out of sight here
            assert page.evaluate("(() => { const e = document.querySelector('.rail .scroll'); return e.scrollHeight - e.clientHeight; })()") <= 1


def test_a_problem_is_shown_and_handed_over(app):
    page, api, desk = app
    run_id = api._runner.add("Open two things", [
        {"kind": "open", "what": "missing", "window": "A"}, {"kind": "wait", "seconds": 1}, {"kind": "press", "keys": "ctrl+t"}, {"kind": "wait", "seconds": 1}])
    nav(page, "Settings")
    page.locator("#status").get_by_text("Waiting for you").wait_for()
    shot(page, "14-status")
    page.locator("#status").get_by_role("button", name="Show").click()
    page.get_by_text("This step didn't work").wait_for()
    page.locator("button.block").nth(1).click()
    page.locator(".drop").get_by_role("option", name="I do it").click()
    page.locator(".block.mine").get_by_text("You do it").wait_for()
    shot(page, "15-stuck")
    page.get_by_role("button", name="Skip this step").click()
    page.get_by_text("You do this one: Press ctrl+t").first.wait_for()
    shot(page, "16-yours")
    page.get_by_role("button", name="I did it").click()
    wait_for(lambda: api._runner.items[run_id]["status"] == "done")
    page.locator("#status").get_by_text("Finished", exact=True).wait_for()
    assert "control+t" not in desk.keys


def test_every_profile_gets_a_chat(app):
    page, _, _ = app
    chats(page)
    page.get_by_text("2 Brave profiles found").wait_for()
    choose(page, "Website", "Claude")
    page.get_by_text("Same site and profile as chat 1").wait_for()
    page.get_by_role("button", name="One chat for each profile").click()
    assert page.locator(".seat:not(.add)").count() == 2 and page.locator(".warn").count() == 0
    shot(page, "17-profiles")


def test_new_steps_are_built(app):
    page, api, desk = app
    hwnd = desk.open("shop").hwnd
    desk.pages[hwnd].buttons = [("AXButton", "Log out", 100, 100), ("AXButton", "Cart", 300, 100)]
    nav(page, "Saved tasks")
    page.get_by_role("button", name="New task").click()
    page.get_by_placeholder("Example: Morning windows").fill("Leave")
    page.get_by_label("What", exact=True).fill("chatgpt.com")
    choose(page, "Place", "Share the screen")
    choose(page, "Browser", "Brave")
    choose(page, "Brave profile", "GE Solutions")
    page.get_by_text("Add a step").click()
    page.get_by_label("Step", exact=True).nth(1).click()
    page.locator(".drop").get_by_role("option", name="Press a button").click()
    page.get_by_text("Show its buttons").click()
    page.locator(".drop").get_by_role("option", name="Log out").click()
    page.get_by_role("switch", name="Go on if it isn't there").click()
    page.get_by_role("button", name="Note and who does it").nth(1).click()
    page.get_by_label("Note: what to do if").fill("If a pop-up asks to stay, press Leave.")
    shot(page, "18-steps")
    page.get_by_role("button", name="Save", exact=True).click()
    page.locator(".rail .item.on").get_by_text("Leave").wait_for()
    first, second = api.tasks()["tasks"][0]["steps"]
    assert first == {"kind": "open", "what": "chatgpt.com", "slot": "auto", "browser": "brave", "profile": "Profile 1"}
    assert second == {"kind": "button", "what": "Log out", "note": "If a pop-up asks to stay, press Leave.", "optional": True}


def test_showing_a_job_and_keeping_it(app, monkeypatch):
    page, api, desk = app
    from nyenz_agent import learn

    monkeypatch.setattr(learn.UserInputMonitor, "start", lambda self: self)
    monkeypatch.setattr(learn.UserInputMonitor, "stop", lambda self: None)
    desk.open("chatgpt.com")
    nav(page, "Saved tasks")
    page.locator(".rail").get_by_role("button", name="Show me once").click()
    page.get_by_role("heading", name="Ready to watch").wait_for()
    assert api._recorder is None, "nothing is watched before Start"
    shot(page, "19-ready")
    page.locator(".watch").get_by_role("button", name="Start").click()
    page.get_by_role("heading", name="I am watching").wait_for()
    waiting = api._runner.add("Later", [{"kind": "wait", "seconds": 1}])
    desk.hit = {"name": "Log out"}
    api._recorder._heard("mouse_down", None, 0)
    page.locator(".watch li").nth(1).get_by_text("Press the button Log out").wait_for()
    assert api._runner.items[waiting]["status"] == "queued", "nothing else moves the mouse while the person shows a job"
    shot(page, "19-watching")
    page.locator("#status").get_by_role("button", name="Stop").click()
    page.get_by_placeholder("Example: Morning windows").fill("Leave ChatGPT")
    page.get_by_label("Other words that start it").fill("log out of chatgpt")
    shot(page, "20-learned")
    page.get_by_role("button", name="Save", exact=True).click()
    page.locator(".rail .item.on").get_by_text("Leave ChatGPT").wait_for()
    wait_for(lambda: api._runner.items[waiting]["status"] == "done")
    page.get_by_label("What should I do?").fill("Log out of ChatGPT")
    page.get_by_label("What should I do?").press("Enter")
    page.get_by_text("I know this one: Leave ChatGPT.").wait_for()


def test_accounts_are_added_timed_and_chosen(app):
    page, api, desk = app
    nav(page, "Accounts")
    for name, email, plan in (("GPT Main", "main@gmail.com", "Paid"), ("GPT Small", "small@gmail.com", "Free")):
        page.get_by_role("button", name="Add an account").click()
        page.get_by_label("Name", exact=True).fill(name)
        page.get_by_label("Gmail or other email").fill(email)
        choose(page, "Plan", plan)
        choose(page, "Brave profile", "GE Solutions")
        if name == "GPT Main":
            shot(page, "21-new-account")
        page.get_by_role("button", name="Save", exact=True).click()
        page.locator(".acc h3").get_by_text(name).wait_for()
    page.get_by_text("Shares its profile").first.wait_for()
    page.get_by_role("button", name="Timer").nth(1).click()
    page.locator(".drop").get_by_role("option", name="Type the time").click()
    page.get_by_label("When is it ready again").fill("in 2 hours")
    page.get_by_role("button", name="Set", exact=True).click()
    page.locator(".ready.wait").get_by_text("2 h").wait_for()
    shot(page, "22-accounts")
    small = next(a for a in api._runner.accounts.all() if a["name"] == "GPT Small")
    api._runner.accounts.set_timer(small["id"], 1)
    page.get_by_text("GPT Small should be ready again.").wait_for()
    nav(page, "Chats")
    choose(page, "Account", "GPT Small")
    assert page.locator(".seat").first.get_by_label("Browser", exact=True).count() == 0
    shot(page, "23-chat-account")
    page.get_by_label("Question", exact=True).fill("hi")
    page.get_by_role("button", name="Start chats").click()
    wait_for(lambda: any(x[2] == "Profile 1" for x in desk.opened))


def test_the_laptop_page(app, monkeypatch):
    page, api, _ = app
    gigabyte = 10**9
    monkeypatch.setattr(api._laptop, "look", lambda: {
        "cpu": 34, "memory": 91, "memory_used": 14.6 * gigabyte, "memory_total": 16 * gigabyte, "graphics": 22, "disk": 71, "disk_free": 140 * gigabyte, "tone": "bad", "word": "Full",  # noqa: E501
        "why": "The memory is almost full, so everything gets slow. Brave takes the most, 6.1 GB. Close something first.", "programs": [
            {"name": n, "cpu": c, "memory": m * gigabyte, "count": k, "mine": mine} for n, c, m, k, mine in
            (("Brave", 12.4, 6.1, 31, False), ("The AI brain", 9.0, 2.4, 1, True), ("Windows itself", 4.2, 1.9, 88, False), ("CapCut", 6.1, 1.3, 4, False), ("This app", 0.8, 0.2, 7, True))]})  # noqa: E501
    nav(page, "Laptop")
    page.get_by_text("Close something first").wait_for()
    page.get_by_text("AI brains").wait_for()
    shot(page, "24-laptop")
    page.get_by_role("button", name="Empty").click()
    page.get_by_text("Emptied.").wait_for()


def test_saying_it_instead_of_typing(app, monkeypatch):
    page, api, _desk = app
    v = api._voice
    page.get_by_role("button", name="Say it instead of typing").click()
    expect_text = "nothing you say goes to the internet"
    assert expect_text in page.locator("body").inner_text()
    page.keyboard.press("Escape")
    import threading

    go = threading.Event()
    monkeypatch.setattr(v, "here", lambda: True)

    def work():
        v.level = 0.6
        go.wait(20)
        v.text, v.count, v.state = "open Notepad and write milk", v.count + 1, "idle"
        v._busy.release()
        v.changed()
    monkeypatch.setattr(v, "_work", work)
    if page.get_by_role("button", name="Cancel").count():
        page.get_by_role("button", name="Cancel").first.click()
    page.get_by_role("textbox", name="What should I do?").fill("Please")
    page.wait_for_timeout(1200)  # the window looks again
    page.get_by_role("button", name="Say it instead of typing").click()
    page.get_by_text("Listening", exact=True).wait_for()
    shot(page, "25-listening")
    go.set()
    wait_for(lambda: page.get_by_role("textbox", name="What should I do?").input_value() == "Please open Notepad and write milk")
    page.evaluate("go('brain')")
    page.get_by_text("Talking to it").scroll_into_view_if_needed()
    shot(page, "26-talking")


def bar_page(page):
    """The small bar in its own page, as wide as its real window."""
    bar = page.context.browser.new_page(viewport={"width": 430, "height": 300})
    bar.goto(page.url + "bar")
    wait_for(lambda: bar.evaluate("!!window.nyenzReady"))
    bar.evaluate("nyenzBar(true)")
    return bar


def bar_shot(bar, name):
    bar.wait_for_timeout(300)
    box = bar.locator("#bar > *").bounding_box()
    assert box["width"] <= 421
    fits = "[...document.querySelectorAll('#bar button')].every((b) => { const r = b.getBoundingClientRect(); return r.right <= 420 && r.width > 20; })"
    assert bar.evaluate(fits), name
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
        bar.screenshot(path=str(SHOTS / f"{name}.png"), clip=box)


def test_the_small_bar_controls_the_watching(app, monkeypatch):
    page, api, desk = app
    from nyenz_agent import learn

    monkeypatch.setattr(learn.UserInputMonitor, "start", lambda self: self)
    monkeypatch.setattr(learn.UserInputMonitor, "stop", lambda self: None)
    aside, sizes = [], []
    api._step_aside, api._size_bar = lambda: aside.append(1), lambda w, h: sizes.append((w, h))
    desk.open("chatgpt.com")
    nav(page, "Saved tasks")
    page.locator(".rail").get_by_role("button", name="Show me once").click()
    wait_for(lambda: aside)
    bar = bar_page(page)
    bar.get_by_text("Get ready, then press Start").wait_for()
    bar_shot(bar, "bar-1-ready")
    bar.get_by_role("button", name="Start").click()
    bar.get_by_text("Watching").wait_for()
    desk.hit = {"name": "Log out"}
    api._recorder._heard("mouse_down", None, 0)
    bar.get_by_text("2 steps").wait_for()
    bar_shot(bar, "bar-2-watching")
    bar.get_by_role("button", name="Pause").click()
    bar.get_by_text("Paused").wait_for()
    api._recorder._heard("mouse_down", None, 0)
    bar.wait_for_timeout(500)
    assert len(api._recorder.steps) == 2, "nothing is watched while it is paused"
    bar.get_by_role("button", name="Undo the last step").click()
    wait_for(lambda: api._recorder.steps == [])
    bar.get_by_role("button", name="Go on").click()
    bar.get_by_text("Watching").wait_for()
    api._recorder._heard("mouse_down", None, 0)
    bar.get_by_text("2 steps").wait_for()
    bar.get_by_role("button", name="Stop").click()
    page.get_by_text("I learned 2 steps").wait_for()
    assert sizes and api.bar()["bar"] is None
    bar.close()


def test_a_question_is_answered_on_the_small_bar(app):
    page, api, _desk = app
    api._in_front = lambda: False
    run_id = api._runner.add("Morning", [{"kind": "me", "message": "Check the text on the page, then press Continue."}, {"kind": "button", "what": "Nowhere"}])
    bar = bar_page(page)
    bar.get_by_text("Your turn").wait_for()
    bar_shot(bar, "bar-3-your-turn")
    bar.get_by_role("button", name="Continue").click()
    bar.get_by_text("This step didn't work").wait_for()
    bar_shot(bar, "bar-4-stuck")
    bar.get_by_role("button", name="Hide this").click()
    wait_for(lambda: api.bar()["bar"] is None)
    assert api._runner.items[run_id]["status"] == "needs_you"
    api._put_away = ""
    bar.get_by_role("button", name="Skip").click()
    wait_for(lambda: api._runner.items[run_id]["status"] == "done")
    api._in_front = lambda: True
    bar.close()


def test_the_model_of_a_chat_is_chosen(app):
    page, api, _desk = app
    nav(page, "Chats")
    seat = page.locator(".seat").nth(1)
    seat.get_by_role("button", name="Models I know").click()
    page.locator(".drop").get_by_role("option", name="Opus 5.6").click()
    page.locator(".seat").nth(1).get_by_label("Effort", exact=True).click()
    page.locator(".drop").get_by_role("option", name="High", exact=True).click()
    page.get_by_label("Question", exact=True).fill("What is azolla?")
    shot(page, "27-models")
    page.get_by_role("button", name="Start chats").click()
    wait_for(lambda: api._runner.items)
    steps = next(iter(api._runner.items.values()))["steps"]
    assert {"kind": "model", "window": "Claude", "model": "Opus 5.6", "effort": "High"} in steps


def test_a_task_is_set_to_work_in_the_background(app):
    page, api, _desk = app
    api._scan = lambda: api._runner.desk.browsers()
    nav(page, "Settings")
    card = page.locator(".card").filter(has_text="Work in the background")
    card.get_by_text("Brave: Nyenz").wait_for()
    card.get_by_role("button", name="Add it").first.click()
    card.get_by_text("switch on Developer mode").wait_for()
    card.scroll_into_view_if_needed()
    shot(page, "28-add-on")
    card.get_by_role("button", name="Copy the address").click()
    page.get_by_text("Copied. Paste it in the Folder box.").wait_for()
    assert "Browser add-on" in api._runner.desk.clip
    nav(page, "Saved tasks")
    page.locator(".rail").get_by_role("button", name="New").click()
    page.get_by_placeholder("Example: Morning windows").fill("Farm news")
    page.get_by_label("What", exact=True).fill("Notepad")
    page.get_by_label("Where it works").click()
    page.locator(".drop").get_by_role("option", name="In the background").click()
    page.get_by_role("button", name="Save", exact=True).click()
    page.get_by_text("In the background I can only use web pages").wait_for()
    page.get_by_label("What", exact=True).fill("claude.ai/new")
    page.locator(".toast .btn").first.click()
    page.get_by_role("button", name="Save", exact=True).click()
    page.locator(".rail .item.on").get_by_text("Farm news").wait_for()
    assert api.tasks()["tasks"][0]["background"] is True
    shot(page, "29-background-task")

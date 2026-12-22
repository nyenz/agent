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
 for (const e of document.querySelectorAll('#main button, #main input, #main textarea, #main h1, #main h2, #main p')) {
   const r = e.getBoundingClientRect(); if (!r.width) continue;
   if (r.right > innerWidth + 1 && !e.closest('.tabs, table')) bad.push('cut off: ' + (e.textContent || e.tagName).slice(0, 40)); }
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
    api._browsers = [{"id": "brave", "name": "Brave", "profiles": [
        {"folder": "Default", "name": "Nyenz"}, {"folder": "Profile 1", "name": "GE Solutions"}]},
        {"id": "edge", "name": "Microsoft Edge", "profiles": []}]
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
        page.wait_for_function("window.nyenzReady")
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
    page.locator(".side").get_by_role("button", name=name, exact=True).click()


def choose(page, label, option):
    page.get_by_label(label, exact=True).first.click()
    drop = page.locator(".drop")
    box = drop.bounding_box()
    size = page.viewport_size
    assert box["x"] >= 0 and box["y"] >= 0 and box["x"] + box["width"] <= size["width"] and box["y"] + box["height"] <= size["height"], "a dropdown is never cut off"
    drop.get_by_role("option", name=option).first.click()


def test_chats_from_start_to_answers(app):
    page, api, desk = app
    shot(page, "1-work")
    nav(page, "Chats")
    page.get_by_text("Add a chat").click()
    choose(page, "Account", "GE Solutions")
    page.get_by_role("button", name="Start").click()
    assert page.locator(".in.wrong").count() == 1
    page.get_by_label("Question", exact=True).fill("What is azolla good for?")
    shot(page, "2-chats")
    desk.on_open = lambda p: setattr(p, "check", len(desk.pages) == 2)
    assert page.locator(".toast.bad").count() == 0, "the error message leaves once the field is filled in"
    page.get_by_role("button", name="Start").click()
    page.get_by_text("Human check").wait_for()
    shot(page, "3-needs-you")
    desk.pages[2].check = False
    wait_for(lambda: any(r["status"] == "done" for r in api._runner.items.values()))
    page.get_by_role("tab", name="Finished").click()
    page.locator(".line").first.click()
    page.locator(".answer pre").first.wait_for()
    assert page.locator(".answer").count() == 3
    shot(page, "4-answers")
    page.locator(".answer").nth(1).get_by_text("Copy", exact=True).click()
    page.get_by_text("Copied.").wait_for()
    assert desk.clip.startswith("Answer 1")
    page.get_by_text("Delete", exact=True).click()
    page.get_by_text("Bring it back").click()
    page.locator(".line").first.wait_for()


def test_pass_along_and_each(app):
    page, api, desk = app
    nav(page, "Chats")
    page.get_by_role("tab", name="A question each").click()
    assert page.get_by_label("Its question").count() == 2
    page.get_by_role("tab", name="Pass answers along").click()
    choose(page, "How many rounds", "2 rounds")
    page.get_by_label("First question").fill("Write a slogan")
    shot(page, "5-pass")
    page.get_by_role("button", name="Start").click()
    wait_for(lambda: any(r["status"] == "done" for r in api._runner.items.values()))
    assert len(desk.pages[1].asked) == 2


def test_work_ai_task_with_question(app):
    page, api, desk = app
    api._brains.local = FakeBrain(["press #1", 'done "Sent"'])
    hwnd = desk.open("mail").hwnd
    desk.pages[hwnd].buttons = [("AXButton", "Send", 100, 100)]
    page.get_by_role("button", name="Start").click()
    assert page.locator(".in.wrong").count() == 1
    page.get_by_label("What should I do?").fill("Send the mail")
    page.get_by_label("What should I do?").press("Control+Enter")
    page.get_by_text("May I do this?").wait_for()
    shot(page, "6-approve")
    page.get_by_role("button", name="Yes, do it").click()
    wait_for(lambda: desk.pages[hwnd].clicked == ["Send"])
    page.get_by_role("tab", name="Finished 1").wait_for()


def test_typing_is_never_lost_while_things_change(app):
    page, api, _ = app
    box = page.get_by_label("What should I do?")
    box.click()
    for word in ("one ", "two ", "three"):
        page.keyboard.type(word)
        api._runner.add("x", [{"kind": "wait", "seconds": 1}])
        page.wait_for_timeout(900)
    assert box.input_value() == "one two three"


def test_pause_and_stop(app):
    page, api, _ = app
    page.get_by_role("button", name="Pause everything").click()
    page.get_by_role("button", name="Go on").wait_for()
    run_id = api._runner.add("Long wait", [{"kind": "wait", "seconds": 5000}])
    page.get_by_role("button", name="Go on").click()
    page.get_by_role("button", name="Stop", exact=True).click()
    wait_for(lambda: api._runner.items[run_id]["status"] == "stopped")


def test_saved_task_is_built_kept_and_started(app):
    page, api, desk = app
    nav(page, "Saved tasks")
    page.get_by_role("button", name="New task").click()
    page.get_by_role("button", name="Save", exact=True).click()
    assert page.locator(".in.wrong").count() == 1
    page.get_by_label("Name", exact=True).fill("Notes")
    page.get_by_label("What", exact=True).fill("notepad")
    page.get_by_label("Call this window").fill("Notes")
    page.get_by_text("Add a step").click()
    page.get_by_label("Step", exact=True).nth(1).click()
    page.locator(".drop").get_by_role("option", name="Paste text").click()
    page.get_by_label("Text", exact=True).fill("milk")
    choose(page, "In which window", "Notes")
    shot(page, "7-editor")
    page.get_by_role("button", name="Back").click()
    page.get_by_text("Leave without saving?").wait_for()
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Save and start").click()
    wait_for(lambda: desk.pages and desk.pages[1].draft == "milk")
    nav(page, "Saved tasks")
    page.get_by_text("Notes").wait_for()
    shot(page, "8-saved")


def test_brain_and_settings(app):
    page, api, _ = app
    nav(page, "AI brain")
    page.get_by_text("Intel(R) Iris(R) Xe Graphics").wait_for()
    shot(page, "9-brain")
    page.get_by_role("switch", name="Use online brains").click()
    wait_for(lambda: api._settings["online_ok"])
    nav(page, "Settings")
    shot(page, "10-settings")
    for name in ("Graphite night", "Forest and gold"):
        page.get_by_role("button", name=name).click()
        shot(page, "11-" + name.split()[0].lower())
    nav(page, "Work")
    shot(page, "12-forest-work")
    assert api._settings["theme"] == "forest"


@pytest.mark.parametrize("width", [430, 700, 1000, 1500])
def test_every_page_fits(app, width):
    page, api, _ = app
    page.set_viewport_size({"width": width, "height": 680})
    for name in ("Work", "Chats", "Saved tasks", "Answers", "AI brain", "Settings"):
        nav(page, name)
        shot(page, f"w{width}-{name.replace(' ', '')}")

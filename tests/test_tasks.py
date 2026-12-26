"""Whole tasks on the pretend computer."""

import pytest
from conftest import wait_for
from fakes import FakeDesktop

from nyenz_agent import steps
from nyenz_agent.store import Folder


def plan(mode, n=2, **more):
    return {"mode": mode, "question": "What is azolla?", "chats": [{"name": f"C{i}", "url": f"https://c{i}.example"} for i in range(1, n + 1)], **more}


def finish(r, run_id, status="done"):
    wait_for(lambda: r.items[run_id]["status"] in {"done", "failed", "stopped"} and r.current == "")
    assert r.items[run_id]["status"] == status, r.items[run_id]["error"] or r.items[run_id]["log"]
    return r.items[run_id]


def stuck(r, run_id):
    """A problem never ends a task by itself: it asks. Returns what it says."""
    wait_for(lambda: r.items[run_id]["status"] == "needs_you")
    assert r.items[run_id]["ask"]["kind"] == "stuck"
    return r.items[run_id]["ask"]["message"]


def test_same_question_to_every_chat(make):
    desk = FakeDesktop()
    r = make(desk)
    run = finish(r, r.add("ask", steps.chat_steps(plan("same", 3))))
    assert run["order"] == ["C1", "C2", "C3"]
    assert run["saved"]["C2"] == "Answer 1 from https://c2.example\nabout What is azolla?"
    assert all(p.asked == ["What is azolla?"] for p in desk.pages.values())
    assert desk.clip == "what the person had copied", "the person's own clipboard comes back"
    assert desk.awake[0] is True and desk.awake[-1] is False


def test_slow_browser_never_gets_the_persons_own_copied_text(make):
    desk = FakeDesktop()
    desk.slow_paste = 0.3  # with the test speed this is slower than a real 5 seconds
    r = make(desk)
    r.speed = 0.1
    run = finish(r, r.add("ask", steps.chat_steps(plan("same", 1))))
    assert desk.pages[1].asked == ["What is azolla?"] and run["saved"]["C1"]
    assert desk.clip == "what the person had copied"


def test_a_draft_already_in_the_box_is_not_lost_or_sent(make):
    desk = FakeDesktop()
    desk.on_open = lambda p: setattr(p, "draft", "my own unfinished words ")
    r = make(desk)
    run_id = r.add("ask", steps.chat_steps(plan("same", 1)))
    wait_for(lambda: r.items[run_id]["status"] == "needs_you")
    assert desk.pages[1].asked == [] and desk.pages[1].draft.startswith("my own unfinished words")


def test_a_question_each(make):
    desk = FakeDesktop()
    p = plan("each")
    p["chats"][0]["question"], p["chats"][1]["question"] = "one?", "two?"
    r = make(desk)
    finish(r, r.add("ask", steps.chat_steps(p)))
    assert [x.asked for x in desk.pages.values()] == [["one?"], ["two?"]]


def test_answers_are_passed_along_for_two_rounds(make):
    desk = FakeDesktop()
    r = make(desk)
    run = finish(r, r.add("pass", steps.chat_steps(plan("pass", rounds=2, note="Improve this:"))))
    one, two = desk.pages[1], desk.pages[2]
    assert one.asked[0] == "What is azolla?"
    assert two.asked[0] == "Improve this:\n\n" + run["saved"]["C1, round 1"]
    assert one.asked[1] == "Improve this:\n\n" + run["saved"]["C2, round 1"]
    assert run["order"] == ["C1, round 1", "C2, round 1", "C1, round 2", "C2, round 2"]


def test_human_check_waits_for_the_person_then_goes_on_by_itself(make):
    desk = FakeDesktop()
    desk.on_open = lambda p: setattr(p, "check", True)
    r = make(desk)
    run_id = r.add("ask", steps.chat_steps(plan("same", 1)))
    wait_for(lambda: r.items[run_id]["status"] == "needs_you")
    assert r.items[run_id]["ask"]["kind"] == "check"
    wait_for(lambda: r.told)
    assert desk.keys == [] and desk.mouse == (0, 0), "nothing is pressed while the check is showing"
    desk.pages[1].check = False  # the person clicked the box
    finish(r, run_id)
    assert desk.pages[1].asked == ["What is azolla?"]


def test_check_in_the_middle_of_an_answer(make):
    desk = FakeDesktop()
    r = make(desk)
    seen = {}

    def opened(page):
        real = page.answer

        def answer(q):
            page.check = True
            seen["page"] = page
            return real(q)
        page.answer = answer
    desk.on_open = opened
    run_id = r.add("ask", steps.chat_steps(plan("same", 1)))
    wait_for(lambda: r.items[run_id]["status"] == "needs_you")
    seen["page"].check = False
    run = finish(r, run_id)
    assert run["saved"]["C1"].startswith("Answer 1")


def test_signed_out_page_calls_the_person(make):
    desk = FakeDesktop()
    desk.on_open = lambda p: setattr(p, "signed_out", True)
    r = make(desk)
    run_id = r.add("ask", steps.chat_steps(plan("same", 1)))
    wait_for(lambda: r.items[run_id]["status"] == "needs_you")
    assert r.items[run_id]["ask"]["kind"] == "sign_in"
    desk.pages[1].signed_out = False
    finish(r, run_id)


def test_site_limit_is_told_in_plain_words(make):
    desk = FakeDesktop()
    desk.on_open = lambda p: setattr(p, "answer", lambda _q: "You've reached your free message limit. Try again later.")
    r = make(desk)
    assert "website's own limit" in stuck(r, r.add("ask", steps.chat_steps(plan("same", 1))))


def test_send_button_that_does_nothing_asks_the_person(make):
    desk = FakeDesktop()
    desk.on_open = lambda p: setattr(p, "dead_send", True)
    r = make(desk)
    run_id = r.add("ask", steps.chat_steps(plan("same", 1)))
    wait_for(lambda: r.items[run_id]["status"] == "needs_you")
    assert "Press it yourself" in r.items[run_id]["ask"]["message"]


def test_password_box_is_never_filled(make):
    desk = FakeDesktop()
    desk.password_focus = True
    r = make(desk)
    assert "password" in stuck(r, r.add("ask", steps.chat_steps(plan("same", 1)))) and desk.pages[1].draft == ""


def test_pause_lock_and_stop(make):
    desk = FakeDesktop()
    r = make(desk)
    r.set_paused(True)
    run_id = r.add("wait", [{"kind": "wait", "seconds": 3000}])
    assert not r.current
    r.set_paused(False)
    wait_for(lambda: r.current == run_id)
    desk.is_locked = True
    wait_for(lambda: "locked" in r.items[run_id]["now"])
    desk.is_locked = False
    wait_for(lambda: "locked" not in r.items[run_id]["now"])
    r.stop(run_id)
    finish(r, run_id, "stopped")


def test_unanswered_question_is_parked_and_the_next_task_runs(make):
    desk = FakeDesktop()
    r = make(desk)
    r.settings.data["park_minutes"] = 0
    first = r.add("first", [{"kind": "me", "message": "Check it"}, {"kind": "press", "keys": "ctrl+t"}])
    second = r.add("second", [{"kind": "wait", "seconds": 1}])
    finish(r, second)
    assert r.items[first]["status"] == "parked" and r.items[first]["ask"]["message"] == "Check it"
    desk.open("x")
    r.reply(first, "")
    finish(r, first)
    assert "control+t" in desk.keys


def test_power_cut_goes_on_from_the_same_step(make):
    desk = FakeDesktop()
    r = make(desk, start=False)
    run_id = r.add("two", [{"kind": "wait", "seconds": 1}, {"kind": "open", "what": "notes"}])
    run = r.items[run_id]
    run.update(status="running", at=1)
    r.save(run)
    again = make(desk)
    done = finish(again, run_id)
    assert len(desk.pages) == 1 and any("same step" in line["text"] for line in done["log"])


def test_power_cut_right_after_sending_never_sends_twice(make):
    desk = FakeDesktop()
    r = make(desk, start=False)
    run_id = r.add("ask", steps.chat_steps(plan("same", 1)))
    run = r.items[run_id]
    run.update(status="running", at=1, committed=True)
    r.save(run)
    again = make(desk)
    assert again.items[run_id]["status"] == "parked" and again.items[run_id]["ask"]["kind"] == "cut_off"
    assert not desk.pages


def test_closed_window_is_opened_again(make):
    desk = FakeDesktop()
    r = make(desk)
    run_id = r.add("notes", [{"kind": "open", "what": "notes", "window": "Notes"}, {"kind": "me", "message": "go"}, {"kind": "paste", "window": "Notes", "text": "milk"}])
    wait_for(lambda: r.items[run_id]["status"] == "needs_you")
    desk.pages.clear()
    r.reply(run_id, "")
    finish(r, run_id)
    assert desk.pages[1].draft == "milk"


def test_missing_app_is_a_plain_message(make):
    r = make(FakeDesktop())
    assert "can't find an app" in stuck(r, r.add("x", [{"kind": "do", "text": "open missing"}]))


# ---------------------------------------------------------------- the AI step
def with_buttons(*names):
    desk = FakeDesktop()
    page = desk.open("shop").hwnd
    desk.pages[page].buttons = [("AXButton", n, 40 + 150 * i, 100) for i, n in enumerate(names)]
    return desk, desk.pages[page]


def test_simple_commands_need_no_brain(make):
    desk = FakeDesktop()
    r = make(desk)
    finish(r, r.add("x", [{"kind": "do", "text": "open notepad"}]))
    assert desk.pages[1].target == "notepad" and r.brains.local.seen == []


def test_ai_presses_and_finishes(make):
    desk, page = with_buttons("Cart", "Help")
    r = make(desk, ["press #2", 'done "Help is open"'])
    run = finish(r, r.add("x", [{"kind": "do", "text": "Show me the help page"}]))
    assert page.clicked == ["Help"] and run["saved"]["Result"] == "Help is open"
    assert "press #2" in r.brains.local.seen[1]


@pytest.mark.parametrize(("answer", "clicked"), [("yes", ["Delete account"]), ("no", [])])
def test_risky_press_asks_first(make, answer, clicked):
    desk, page = with_buttons("Delete account")
    r = make(desk, ["press #1", 'done "ok"'])
    run_id = r.add("x", [{"kind": "do", "text": "Tidy up"}])
    wait_for(lambda: r.items[run_id]["status"] == "needs_you")
    assert r.items[run_id]["ask"]["kind"] == "approve" and page.clicked == []
    r.reply(run_id, answer)
    finish(r, run_id)
    assert page.clicked == clicked


def test_own_app_in_front_is_never_clicked(make):
    """The person typed the task and answered in our window, so our window is in front (0)."""
    desk, page = with_buttons("Delete account")
    desk.front = 0
    r = make(desk, ["press #1", 'done "ok"'])
    run_id = r.add("x", [{"kind": "do", "text": "Tidy up"}])
    wait_for(lambda: r.items[run_id]["status"] == "needs_you")
    desk.front = 0
    r.reply(run_id, "yes")
    finish(r, run_id)
    assert page.clicked == ["Delete account"]
    desk.front = 0
    finish(r, r.add("y", [{"kind": "do", "text": "type good morning everyone"}]))
    assert page.draft == "good morning everyone"
    desk.front = 0
    finish(r, r.add("z", [{"kind": "paste", "text": "!"}]))
    assert page.draft == "good morning everyone!"


def test_dangerous_text_is_refused(make):
    desk, page = with_buttons("Run")
    r = make(desk, ['type "Remove-Item -Recurse -Force C:/"', 'done "ok"'])
    finish(r, r.add("x", [{"kind": "do", "text": "Clean the disk"}]))
    assert page.draft == ""


def test_ai_that_repeats_itself_is_stopped(make):
    desk, _ = with_buttons("Next")
    r = make(desk, ["press #1"] * 20)
    assert "stronger brain" in stuck(r, r.add("x", [{"kind": "do", "text": "Go to the end"}])) and len(desk.pages[1].clicked) <= 3


def test_small_model_is_freed_from_a_control_that_does_nothing(make):
    desk, page = with_buttons("Menu", "Settings")
    r = make(desk, ["press #1", "press #1", "press #1", "press #2", 'done "ok"'])
    finish(r, r.add("x", [{"kind": "do", "text": "Go to the settings"}]))
    assert page.clicked == ["Menu", "Menu", "Settings"]


def test_ai_question_gets_the_persons_answer(make):
    desk, _ = with_buttons("Red", "Blue")
    r = make(desk, ['say "Which colour?"', 'done "Blue"'])
    run_id = r.add("x", [{"kind": "do", "text": "Pick my colour"}])
    wait_for(lambda: r.items[run_id]["status"] == "needs_you")
    r.reply(run_id, "Blue please")
    finish(r, run_id)
    assert "Blue please" in r.brains.local.seen[-1]


def test_only_well_formed_steps_are_saved():
    for bad in ([], "x", [{"kind": "format"}], [{"kind": "open"}], [{"kind": "press", "keys": "ctrl+banana"}], [{"kind": "send", "text": "x"}]):
        with pytest.raises(ValueError):
            steps.clean(bad)
    assert steps.clean([{"kind": "open", "what": " a ", "evil": 1}]) == [{"kind": "open", "what": "a"}]


def test_deleted_items_come_back():
    folder = Folder("tasks")
    item = folder.save({"name": "x"})
    folder.delete(item["id"])
    assert folder.all() == [] and folder.all(trash=True)
    folder.restore(item["id"])
    assert folder.all()[0]["name"] == "x"
    with pytest.raises(ValueError):
        folder.get("../settings")


# ---------------------------------------------------------------- something unexpected
def test_known_popup_is_closed_and_the_step_goes_on(make):
    desk = FakeDesktop()
    desk.on_open = lambda p: setattr(p, "popup", "Not now")
    r = make(desk)
    run = finish(r, r.add("ask", steps.chat_steps(plan("same", 1))))
    assert desk.pages[1].clicked == ["Not now"] and run["saved"]["C1"].startswith("Answer 1")
    assert any("Closed a pop-up" in x["text"] for x in run["log"])


def test_popups_stay_when_switched_off_and_notes_still_count(make):
    desk = FakeDesktop()
    page = desk.pages[desk.open("shop").hwnd]
    page.popup = "Not now"
    r = make(desk)
    r.settings.data["close_popups"] = False
    finish(r, r.add("x", [{"kind": "popups"}]))
    assert page.clicked == []
    page.popup = "Never"
    finish(r, r.add("y", [{"kind": "paste", "text": "hi", "note": "If a pop-up asks to save the password, press Never."}]))
    assert page.clicked == ["Never"] and page.draft == "hi"


def test_the_brain_looks_at_what_nobody_expected(make):
    desk, page = with_buttons("Take the tour later")
    page.extras = [("Cart", 40, 400, lambda: None)]
    r = make(desk, ["press #1"])
    run_id = r.add("x", [{"kind": "button", "what": "Pay desk"}])
    wait_for(lambda: page.clicked == ["Take the tour later"])
    page.extras.append(("Pay desk", 300, 500, lambda: None))
    finish(r, run_id)
    assert page.clicked[-1] == "Pay desk" and "Pay desk" in r.brains.local.seen[0]


def test_what_the_brain_sees_is_told_and_it_never_presses_risky_things(make):
    desk, page = with_buttons("Delete account")
    r = make(desk, ['say "A page about cookies"', "press #1"])
    assert "What I see: A page about cookies" in stuck(r, r.add("x", [{"kind": "button", "what": "Pay desk"}]))
    r.reply(r.current, "again")
    wait_for(lambda: r.items[r.current]["ask"] and "needs your yes" in r.items[r.current]["ask"]["message"])
    assert page.clicked == []


# ---------------------------------------------------------------- handing steps over
def test_i_do_it_then_it_goes_on(make):
    desk = FakeDesktop()
    r = make(desk)
    run_id = r.add("x", [{"kind": "open", "what": "missing", "window": "Notes"}, {"kind": "paste", "window": "Notes", "text": "milk"}])
    stuck(r, run_id)
    desk.open("notes")
    r.reply(run_id, "done")
    finish(r, run_id)
    assert desk.pages[1].draft == "milk"


def test_steps_for_me_and_skipped_steps(make):
    desk = FakeDesktop()
    desk.open("page")
    r = make(desk)
    r.set_paused(True)
    run_id = r.add("x", [{"kind": "press", "keys": "ctrl+t"}, {"kind": "copy", "save": "Mine"}, {"kind": "press", "keys": "ctrl+w"}])
    r.step_by(run_id, 1, "me")
    r.step_by(run_id, 2, "skip")
    r.set_paused(False)
    wait_for(lambda: r.items[run_id]["status"] == "needs_you")
    assert r.items[run_id]["ask"]["kind"] == "yours"
    desk.clip = "copied by hand"
    r.reply(run_id, "done")
    run = finish(r, run_id)
    assert run["saved"]["Mine"] == "copied by hand" and "control+w" not in desk.keys
    with pytest.raises(ValueError):
        r.step_by(run_id, 0, "me")


def test_a_parked_problem_can_be_done_by_hand_later(make):
    desk = FakeDesktop()
    r = make(desk)
    r.settings.data["park_minutes"] = 0
    first = r.add("first", [{"kind": "open", "what": "missing"}, {"kind": "wait", "seconds": 1}])
    finish(r, r.add("second", [{"kind": "wait", "seconds": 1}]))
    wait_for(lambda: r.items[first]["status"] == "parked")
    r.reply(first, "skip")
    assert any(x["text"] == "Skipped" for x in finish(r, first)["log"])


# ---------------------------------------------------------------- taking the answer
def with_copy(page, desk, text):
    page.extras = [("Copy", 40, 200, lambda: setattr(desk, "clip", "What is azolla?")), ("Copy", 40, 600, lambda: setattr(desk, "clip", text))]


def test_the_pages_own_copy_button_is_used(make):
    desk = FakeDesktop()
    nice = "**Answer 1** from https://c1.example\n\n```py\nabout = 'What is azolla?'\n```"
    desk.on_open = lambda p: with_copy(p, desk, nice)
    r = make(desk)
    run = finish(r, r.add("ask", steps.chat_steps(plan("same", 1))))
    assert run["saved"]["C1"] == nice and desk.clip == "what the person had copied"
    code = steps.chat_steps(plan("same", 1))
    code[-1]["take"] = "code"
    assert finish(r, r.add("code", code))["saved"]["C1"] == "about = 'What is azolla?'"


def test_a_copy_button_of_something_else_is_not_trusted(make):
    desk = FakeDesktop()
    desk.on_open = lambda p: with_copy(p, desk, "Something completely different that was copied")
    r = make(desk)
    run = finish(r, r.add("ask", steps.chat_steps(plan("same", 1))))
    assert run["saved"]["C1"] == "Answer 1 from https://c1.example\nabout What is azolla?"


def test_a_broken_answer_is_tried_again_once(make):
    desk = FakeDesktop()

    def opened(p):
        p.answer = lambda _q: "Something went wrong"
        p.extras = [("Retry", 40, 600, lambda: p.lines.__setitem__(-1, "Azolla is a small fern"))]
    desk.on_open = opened
    r = make(desk)
    assert finish(r, r.add("ask", steps.chat_steps(plan("same", 1))))["saved"]["C1"] == "Azolla is a small fern"


# ---------------------------------------------------------------- Enter, and words typed once
def test_type_and_press_enter_is_one_command(make):
    desk = FakeDesktop()
    page = desk.pages[desk.open("page").hwnd]
    r = make(desk)
    finish(r, r.add("x", [{"kind": "do", "text": "type hello there and press enter"}]))
    assert page.asked == ["hello there"] and r.brains.local.seen == []


def test_words_are_never_typed_twice_and_search_boxes_get_enter(make):
    desk, page = with_buttons("x")
    page.buttons = [("AXTextField", "Search", 40, 100)]
    r = make(desk, ['type #1 "azolla"', 'done "ok"'])
    finish(r, r.add("x", [{"kind": "do", "text": "Look up azolla in this shop"}]))
    assert page.asked == ["azolla"]
    page.buttons = [("AXTextField", "Name", 40, 100)]
    r.brains.local.replies = ['type #1 "David"', 'type #1 "David"', 'done "ok"']
    finish(r, r.add("y", [{"kind": "do", "text": "Fill in my name"}]))
    assert page.draft == "David" and "Do not type them again" in r.brains.local.seen[-1]


# ---------------------------------------------------------------- browser profiles
def test_profiles_by_command(make):
    desk = FakeDesktop()
    r = make(desk)
    run = finish(r, r.add("x", [{"kind": "do", "text": "How many Brave profiles do I have?"}]))
    assert run["saved"]["Result"] == "You have 2 Brave profiles: Nyenz, GE Solutions."
    finish(r, r.add("x", [{"kind": "do", "text": "open all my brave profiles"}]))
    assert desk.opened == [("browser:", "brave", "Default"), ("browser:", "brave", "Profile 1")]
    assert (desk.pages[1].win.x, desk.pages[2].win.x) == (0, 500)
    finish(r, r.add("x", [{"kind": "do", "text": "Open Brave profile GE Solutions at chatgpt"}]))
    assert desk.opened[-1] == ("https://chatgpt.com", "brave", "Profile 1")
    assert "You have 2 Brave profiles" in stuck(r, r.add("x", [{"kind": "do", "text": "open the profile Bananas"}]))


def test_windows_share_the_screen(make):
    desk = FakeDesktop()
    r = make(desk)
    finish(r, r.add("x", [{"kind": "open", "what": f"a{n}", "slot": "auto"} for n in range(5)]))
    spots = [(p.win.x, p.win.y, p.win.w) for p in desk.pages.values()]
    assert spots == [(0, 0, 333), (333, 0, 333), (666, 0, 333), (0, 400, 500), (500, 400, 500)]


# ---------------------------------------------------------------- learning a job
def shown(desk, *actions):
    """Play the person: ('click', name) / ('type', box, text, how it ends)."""
    from nyenz_agent.learn import Recorder

    rec = Recorder(desk)
    rec._seen = {w.hwnd for w in desk.windows()}
    for what, *rest in actions:
        if what == "click":
            desk.hit = {"name": rest[0], **(rest[1] if len(rest) > 1 else {})}
            rec.handle("mouse_down")
        elif what == "key":
            rec.handle("key_down", *rest)
        else:
            box, text, end = rest
            desk.box = {"name": box, "value": text, "key": (box,)}
            rec.handle("key_down", ord(text[0].upper()))
            if end == "enter":
                desk.box = {"name": box, "value": "", "key": (box,)}  # the page empties the box at once
                rec.handle("key_down", 13)
            desk.box = None
    rec.finish_typing()
    return steps.clean(rec.steps)


def test_a_shown_job_becomes_steps_and_runs_again(make):
    desk = FakeDesktop()
    desk.open("shop")
    got = shown(desk, ("click", "Search", {"type": 50004}), ("type", "Search", "azolla", "enter"), ("click", "Cart"),
                ("click", "", {"press": True}), ("click", ""), ("key", 34))
    assert got == [
        {"kind": "open", "what": "shop", "window": "shop", "slot": "as_is"},
        {"kind": "type", "what": "Search", "text": "azolla", "window": "shop", "enter": True},
        {"kind": "button", "what": "Cart", "window": "shop"},
        {"kind": "me", "window": "shop",
         "message": "Click the button without a name, as you did when you showed me, then press Continue."},
        {"kind": "press", "keys": "pagedown", "window": "shop"}]
    desk.on_open = lambda p: p.buttons.extend([("AXTextField", "Search", 40, 100), ("AXButton", "Cart", 300, 100)])
    r = make(desk)
    finish(r, r.add("again", [s for s in got if s["kind"] != "me"]))
    assert desk.pages[2].asked == ["azolla"] and desk.pages[2].clicked[-1] == "Cart"


def test_passwords_and_human_checks_are_never_learned():
    desk = FakeDesktop()
    desk.open("bank")
    from nyenz_agent.learn import Recorder

    rec = Recorder(desk)
    desk.box = {"name": "Password", "password": True, "value": "secret123"}
    for letter in "SECRET":
        rec.handle("key_down", ord(letter))
    desk.box, desk.hit = None, {"name": "Verify you are human"}
    rec.handle("mouse_down")
    assert [s["kind"] for s in rec.steps] == ["open", "me"] and "secret" not in str(rec.steps)


def test_copy_and_paste_between_windows_is_learned():
    desk = FakeDesktop()
    desk.open("claude.ai")
    desk.clip = "The answer"
    from nyenz_agent.learn import Recorder

    rec = Recorder(desk)
    desk.hit = {"name": "Copy", "last": True}
    rec.handle("mouse_down")
    desk.open("Auto-Edit")
    desk.box = {"name": "Paste it here", "value": "The answer"}
    rec.handle("key_down", 86, {"ctrl"})
    rec.finish_typing()
    assert [s["kind"] for s in steps.clean(rec.steps)] == ["open", "button", "copy", "open", "type"]
    assert rec.steps[1]["pick"] == "last" and rec.steps[2]["what"] == "clipboard" and rec.steps[-1]["text"] == "{{Copied}}"


def test_the_way_the_ai_did_it_can_be_kept(make, home):
    from nyenz_agent import learn
    from nyenz_agent.api import Api
    from nyenz_agent.brains import Brains

    desk, page = with_buttons("Cart", "Help")
    desk.on_open = lambda p: setattr(p, "buttons", list(page.buttons))
    api = Api(desk, watch_input=False, speed=0.05)
    try:
        from fakes import FakeBrain

        assert isinstance(api._brains, Brains)
        api._brains.local = FakeBrain(["press #2", 'done "ok"'])
        first = api.start_task("Show me the help page")["id"]
        wait_for(lambda: api._runner.items[first]["status"] == "done" and not api._runner.current)
        row = next(x for x in api.state()["runs"] if x["id"] == first)
        assert row["can_learn"]
        task = api.remember(first)["task"]
        assert [s["kind"] for s in task["steps"]] == ["open", "button"]
        again = api.start_task("show me the help page, please.")
        assert again["known"] == "Show me the help page"
        wait_for(lambda: api._runner.items[again["id"]]["status"] == "done")
        assert desk.pages[2].clicked == ["Help"] and len(api._brains.local.seen) == 2, "no thinking the second time"
        assert learn.known_task("something else", api._tasks.all()) is None
    finally:
        api._close()


def test_a_kept_risky_press_still_asks(make):
    desk, page = with_buttons("Delete account")
    r = make(desk, ["press #1", 'done "ok"'])
    run_id = r.add("x", [{"kind": "do", "text": "Tidy up"}])
    wait_for(lambda: r.items[run_id]["status"] == "needs_you")
    r.reply(run_id, "yes")
    way = finish(r, run_id)["way"]
    assert way[-1] == {"kind": "button", "what": "Delete account", "ask": True}
    again = r.add("y", steps.clean(way[1:]))
    wait_for(lambda: r.items[again]["status"] == "needs_you")
    r.reply(again, "no")
    finish(r, again)
    assert page.clicked == ["Delete account"]


# ---------------------------------------------------------------- accounts
def login_site(desk, signed=""):
    """A pretend chat site with an account menu, a Google button and Google's list of accounts."""
    state = {"who": signed}

    def draw(p, step=""):
        p.title, p.words, p.extras = "", "", []
        p.signed_out = not state["who"]
        if step == "google":
            p.title, p.words = "Sign in - Google Accounts", "Choose an account\nto continue to the site"
            p.extras = [(f"{a} {a}@gmail.com", 40, 100 + 60 * i, lambda a=a: (state.update(who=a), draw(p))) for i, a in enumerate(("main", "small"))]
        elif not state["who"]:
            p.extras = [("Continue with Google", 40, 200, lambda: draw(p, "google"))]
        else:
            p.extras = [("NK", 20, 700, lambda: p.extras.append(("Log out", 20, 640, lambda: (state.update(who=""), draw(p)))))]
    desk.on_open = draw
    return state


def account(r, name, email="", profile="Default", site="chatgpt", **more):
    return r.accounts.save({"name": name, "site": site, "email": email, "browser": "brave", "profile": profile, **more})


def test_an_account_with_its_own_profile_needs_no_signing_in(make):
    desk = FakeDesktop()
    login_site(desk, "main")
    r = make(desk)
    a = account(r, "GPT Main", "main@gmail.com")
    finish(r, r.add("x", [{"kind": "signin", "account": a["id"], "window": "GPT"}]))
    assert desk.pages[1].clicked == [] and desk.opened == [("https://chatgpt.com/", "brave", "Default")]
    assert r.accounts.all()[0]["signed_in"]


def test_accounts_that_share_a_profile_are_changed(make):
    desk = FakeDesktop()
    state = login_site(desk, "main")
    r = make(desk)
    main, small = account(r, "GPT Main", "main@gmail.com"), account(r, "GPT Small", "small@gmail.com")
    steps_ = [{"kind": "signin", "account": small["id"], "window": "GPT"}, {"kind": "send", "window": "GPT", "text": "hi"}, {"kind": "read", "window": "GPT"},
              {"kind": "signout", "account": small["id"], "window": "GPT"}]
    run = finish(r, r.add("x", steps_))
    assert desk.pages[1].clicked == ["NK", "Log out", "Continue with Google", "small small@gmail.com", "NK", "Log out"]
    assert run["saved"]["GPT"].startswith("Answer 1") and state["who"] == ""
    assert not any(a["signed_in"] for a in r.accounts.all()) and main["id"] != small["id"]


def test_googles_own_questions_are_the_persons(make):
    desk = FakeDesktop()
    state = login_site(desk)
    r = make(desk)
    a = account(r, "GPT", "stranger@gmail.com")
    run_id = r.add("x", [{"kind": "signin", "account": a["id"], "window": "GPT"}])
    wait_for(lambda: r.items[run_id]["status"] == "needs_you")
    assert "stranger@gmail.com in Google's list" in r.items[run_id]["ask"]["message"]
    page = desk.pages[1]
    page.words = "Enter your password"
    state["who"] = "stranger"
    page.title, page.extras, page.signed_out = "", [], False
    finish(r, run_id)


def test_gemini_switches_and_never_signs_out(make):
    desk = FakeDesktop()
    r = make(desk)
    a = account(r, "Gem", "me@gmail.com", site="gemini")
    desk.on_open = lambda p: setattr(p, "extras", [("Google Account: David (me@gmail.com)", 900, 10, lambda: None)])
    finish(r, r.add("x", [{"kind": "signin", "account": a["id"], "window": "G"}, {"kind": "signout", "account": a["id"], "window": "G"}]))
    assert desk.opened[0][0] == "https://gemini.google.com/app?authuser=me@gmail.com" and desk.pages[1].clicked == []


def test_a_used_up_account_waits_until_its_time_and_goes_on(make):
    import time

    desk = FakeDesktop()

    def opened(p):
        if len(desk.pages) == 1:
            real, seen = p.answer, []
            p.answer = lambda q: (seen.append(q), real(q) if len(seen) > 1 else "5-hour limit reached - resets in 2 hours")[1]
    desk.on_open = opened
    r = make(desk)
    a = account(r, "GPT Main")
    chats = plan("same", 2)
    chats["chats"][0] = {"name": "C1", "account": a["id"], "url": "https://chatgpt.com/"}
    run_id = r.add("ask", steps.chat_steps(chats))
    wait_for(lambda: r.items[run_id]["status"] == "sleeping")
    run = r.items[run_id]
    assert run["saved"]["C2"].startswith("Answer 1"), "the other chat is finished first"
    kept = r.accounts.get(a["id"])
    assert abs(kept["ready_at"] - time.time() - 7200) < 60 and not kept["ready_about"] and "goes on by itself" in " ".join(r.told)
    finish(r, r.add("other", [{"kind": "wait", "seconds": 1}]))
    r.wake_now(run_id)
    run = finish(r, run_id)
    assert run["saved"]["C1"].startswith("Answer 2") and desk.pages[1].asked == ["What is azolla?"] * 2


def test_timers_tell_once_and_are_right_after_a_restart(make):
    import time

    r = make(FakeDesktop())
    a = account(r, "Claude Free", site="claude")
    r.accounts.used_up(a["id"], "You've reached your limit. Resets in 1 hour")
    r.accounts.used_up(a["id"], "You have hit your limit")
    guess = r.accounts.get(a["id"])
    assert guess["ready_about"] and abs(guess["ready_at"] - time.time() - 3600) < 5, "without a time, the last wait is the guess"
    assert r.accounts.became_ready() == []
    r.accounts.set_timer(a["id"], time.time() - 5)
    from nyenz_agent.accounts import Accounts

    assert [x["name"] for x in Accounts().became_ready()] == ["Claude Free"] and Accounts().became_ready() == []


def test_accounts_are_checked():
    from nyenz_agent.accounts import clean

    for bad in ({"site": "x", "name": "a"}, {"site": "claude", "name": ""}, {"site": "gemini", "name": "g"}, {"site": "claude", "name": "c", "email": "nyenz"}, {"site": "other", "name": "o"}):  # noqa: E501
        with pytest.raises(ValueError):
            clean(bad)
    assert clean({"site": "claude", "name": " c ", "password": "x"}) == {"site": "claude", "name": "c", "plan": "free", "email": ""}


# ------------------------------------------------------------------ side by side, files, the side panel, learning from the person
def test_another_task_works_while_one_waits_for_an_answer(make):
    desk = FakeDesktop()
    r = make(desk)
    desk.on_open = lambda p: setattr(p, "answer", lambda q: f"slow words about {q}") if "c1" in p.target else None
    slow = r.add("slow", steps.chat_steps(plan("same", 1)))
    wait_for(lambda: 1 in desk.pages and desk.pages[1].asked)
    desk.pages[1].ready_at = 1e18  # still thinking
    other = r.add("other", [{"kind": "open", "what": "Notepad", "window": "N"}, {"kind": "type", "text": "milk", "window": "N"}])
    wait_for(lambda: r.items[other]["status"] == "done")
    assert r.items[slow]["status"] == "running" and desk.pages[2].draft == "milk"
    desk.pages[1].ready_at = 0
    run = finish(r, slow)
    assert run["saved"]["C1"] == "slow words about What is azolla?" and desk.front == 1, "its own window came back to the front"
    wait_for(lambda: not r.jobs)
    assert not r.screen.locked()


def test_tasks_side_by_side_never_mix_their_words(make):
    desk = FakeDesktop()
    r = make(desk)
    ids = [r.add(f"t{n}", steps.chat_steps(plan("pass", 2, rounds=2) | {"question": f"question {n}"})) for n in range(4)]
    for n, run_id in enumerate(ids):
        wait_for(lambda i=run_id: r.items[i]["status"] == "done", 60)
        assert r.items[run_id]["saved"]["C1, round 1"].endswith(f"question {n}")
    assert all(len(p.asked) == 2 for p in desk.pages.values()) and len(desk.pages) == 8
    assert desk.clip == "what the person had copied"


def test_one_at_a_time_when_that_is_chosen_and_stop_stops_only_one(make):
    desk = FakeDesktop()
    r = make(desk)
    r.settings.set("side_by_side", False)
    a = r.add("a", steps.chat_steps(plan("same", 1)))
    wait_for(lambda: 1 in desk.pages and desk.pages[1].asked)
    desk.pages[1].ready_at = 1e18
    b = r.add("b", [{"kind": "open", "what": "Notepad", "window": "N"}])
    wait_for(lambda: r.items[a].get("now", "").startswith("C1"))
    assert r.items[b]["status"] == "queued"
    r.settings.set("side_by_side", True)
    r.wake.set()
    wait_for(lambda: r.items[b]["status"] == "done")
    r.stop(a)
    finish(r, a, "stopped")
    wait_for(lambda: not r.jobs)
    assert r.items[b]["status"] == "done" and not r.screen.locked()


def test_a_question_to_the_person_does_not_hold_up_a_ready_answer(make):
    desk = FakeDesktop()
    r = make(desk)
    r.settings.set("park_minutes", 1)
    a = r.add("a", steps.chat_steps(plan("same", 1)))
    wait_for(lambda: 1 in desk.pages and desk.pages[1].asked)
    desk.pages[1].ready_at = 1e18
    b = r.add("b", [{"kind": "me", "message": "Look at this"}])
    wait_for(lambda: r.items[b]["status"] == "needs_you")
    desk.pages[1].ready_at = 0
    wait_for(lambda: r.items[a]["status"] == "done")
    assert r.items[b]["status"] == "parked"
    r.reply(b, "")
    finish(r, b)


def test_a_button_is_pressed_without_the_mouse_while_the_person_uses_it(make):
    desk = FakeDesktop()
    desk.on_open = lambda p: setattr(p, "extras", [("Export", 100, 100, lambda: p.lines.append("Exported"))])
    r = make(desk)
    idle = {"s": 99.0}
    r.person_idle = lambda: idle["s"]
    run_id = r.add("quiet", [{"kind": "open", "what": "Shop", "window": "S"}, {"kind": "wait", "seconds": 1}, {"kind": "button", "what": "Export", "window": "S"}])
    wait_for(lambda: r.items[run_id]["at"] == 1)
    idle["s"] = 0.0  # the person is writing something
    run = finish(r, run_id)
    assert desk.quiet_presses == ["Export"] and desk.pages[1].lines[-1] == "Exported" and desk.pages[1].clicked == []
    assert any("without your mouse" in x["text"] for x in run["log"])


def test_files_go_in_and_come_out(make, home):
    from nyenz_agent.paths import user_folder

    desk = FakeDesktop()
    report = user_folder("Documents") / "My report.pdf"
    report.write_bytes(b"%PDF")
    desk.on_open = lambda p: setattr(p, "extras", [("Download", 100, 100, lambda: (user_folder("Downloads") / "result.csv").write_text("a,b"))])
    r = make(desk)
    run = finish(r, r.add("files", [{"kind": "open", "what": "https://c.example", "window": "C"}, {"kind": "attach", "what": f'"{report}"', "window": "C"},
                                    {"kind": "download", "what": "Download", "window": "C"}, {"kind": "tofile", "what": "Notes: one", "text": "It is at {{Download}}"},
                                    {"kind": "tofile", "what": "Notes: one", "text": "second"}]))
    assert "FILE My report.pdf" in desk.pages[1].draft and desk.clip == "what the person had copied"
    folder = user_folder("Documents") / "Nyenz Automation Agent"
    assert (folder / "Notes one.txt").read_text().endswith("result.csv") and (folder / "Notes one (2).txt").read_text() == "second"
    assert run["saved"]["Download"].endswith("result.csv")
    bad = r.add("bad", [{"kind": "tofile", "what": "run.bat", "text": "del"}])
    assert "can run by themselves" in stuck(r, bad)
    r.reply(bad, "skip")
    finish(r, bad)


def test_the_side_panel_is_copied_not_the_answer(make):
    desk = FakeDesktop()
    desk.on_open = lambda p: setattr(p, "extras", [("Copy", 100, 500, lambda: setattr(desk, "clip", "\n".join(p.lines[-2:]))),
                                                   ("Copy", 800, 60, lambda: setattr(desk, "clip", "<html>the page</html>"))])
    r = make(desk)
    run = finish(r, r.add("panel", [{"kind": "open", "what": "https://c.example", "window": "C"}, {"kind": "send", "text": "make a page", "window": "C"},
                                    {"kind": "read", "window": "C", "take": "panel", "save": "Page"}]))
    assert run["saved"]["Page"] == "<html>the page</html>" and desk.clip == "what the person had copied"


class PretendWatcher:
    does = [{"kind": "button", "what": "Export now", "window": "S"}]

    def __init__(self, _desk):
        pass

    def know(self, windows):
        self.known = windows

    def start(self):
        return self

    def stop(self):
        return [dict(s) for s in self.does]


def test_what_the_person_did_is_kept_for_next_time(home, monkeypatch):
    from nyenz_agent import learn
    from nyenz_agent.api import Api

    monkeypatch.setattr(learn, "Recorder", PretendWatcher)
    api = Api(FakeDesktop(), watch_input=False, speed=0.05)
    r = api._runner
    r.can_watch = True
    missing = {"kind": "button", "what": "Export", "window": "S"}
    task = api.save_task({"name": "Shop", "steps": [{"kind": "open", "what": "Shop", "window": "S"}, missing, {"kind": "wait", "seconds": 1}]})["task"]
    run_id = api.start_steps("Shop", task["steps"], task["id"])["id"]
    stuck(r, run_id)
    r.reply(run_id, "done")
    finish(r, run_id)
    assert next(x for x in api.state()["runs"] if x["id"] == run_id)["can_keep"]
    kept = api.keep_mine(run_id)["task"]
    assert [s.get("what") for s in kept["steps"]] == ["Shop", "Export now", None]
    assert not next(x for x in api.state()["runs"] if x["id"] == run_id)["can_keep"]
    skipped = api.start_steps("Shop", task["steps"], task["id"])["id"]
    stuck(r, skipped)
    r.reply(skipped, "skip")
    assert "mine" not in finish(r, skipped)


# ------------------------------------------------------------------ Show me once understands a chat
def person(desk):
    """Someone working in the pretend browser while the recorder looks on."""
    from nyenz_agent.freefall.act.events import OSEvent
    from nyenz_agent.learn import Recorder

    rec = Recorder(desk)

    class Person:
        def write(self, text, paste=False, menu=False):
            page = desk.pages[desk.front]
            if paste:
                desk.clip, page.draft = text, text
            else:
                page.draft = text
            desk.box = {"name": "Message", "value": page.draft, "key": (desk.front,)}
            if menu:
                desk.hit = {"name": "Message", "type": 50004}
                rec.handle("right_down")
                desk.hit = {"name": "Paste Ctrl+V", "type": 50011}
                rec.handle("mouse_down")
            elif paste:
                rec.handle("key_down", 86, {"ctrl"})
            else:
                rec.handle("key_down", ord(text[0].upper()))

        def enter(self):
            rec.handle("key_down", 13)
            desk.post(OSEvent("key_down", key="return"))
            desk.post(OSEvent("key_up", key="return"))
            desk.box = {"name": "Message", "value": "", "key": (desk.front,)}

        def wait(self):
            page = desk.pages[desk.front]
            wait_for(lambda: desk.page_text(desk.front) and not page.pending)
            return "\n".join(page.lines[-2:])

        def copy(self, text, **more):
            desk.clip, desk.hit = text, {"name": "Copy", **more}
            rec.handle("mouse_down")

        def done(self):
            rec.finish()
            return steps.clean(rec.steps)

    return Person(), rec


def test_ask_wait_copy_and_paste_in_the_same_chat(make):
    """The job that failed: write hi, wait, copy the answer (not my own hi), paste it in the same chat, wait."""
    desk = FakeDesktop()
    desk.open("https://claude.ai/new")
    me, _rec = person(desk)
    me.write("hi")
    me.enter()
    answer = me.wait()
    me.copy(answer, nth=2)
    me.write(answer, paste=True)
    me.enter()
    me.wait()
    got = me.done()
    first = "https://claude.ai/new answer"
    assert [(s["kind"], s.get("text") or s.get("save")) for s in got] == [
        ("open", None), ("send", "hi"), ("read", first), ("send", "{{" + first + "}}"), ("read", first + " 2")]
    again = FakeDesktop()
    r = make(again)
    run = finish(r, r.add("again", got))
    page = again.pages[1]
    assert page.asked[0] == "hi" and page.asked[1] == run["saved"][first] and page.asked[1].startswith("Answer 1") and len(page.asked) == 2


def test_my_own_message_and_a_right_click_paste_are_told_apart():
    desk = FakeDesktop()
    desk.open("https://claude.ai/new")
    me, rec = person(desk)
    me.write("hi there")
    me.enter()
    me.wait()
    me.copy("hi there", nth=1)
    me.write("hi there", paste=True, menu=True)
    me.enter()
    got = me.done()
    assert [s["kind"] for s in got] == ["open", "send", "copy", "read", "send"], "it waits for the first answer before it sends again"
    assert got[2]["what"] == "mine" and got[4]["text"] == "{{My message}}"
    rec.undo()
    assert [s["kind"] for s in rec.steps] == ["open", "send", "copy"]


def with_models(page, now="Sonnet 5.6 High", offers=("Sonnet 5.6", "Opus 5.6"), deeper=("Haiku 5.5",)):
    """A page with Claude's own kind of model menu."""
    state = {"model": now.rsplit(" ", 1)[0], "effort": now.rsplit(" ", 1)[1]}

    def closed():
        page.extras = [(f"{state['model']} {state['effort']}", 850, 755, opened)]

    def choose(key, value):
        def run():
            state[key] = value
            closed()
        return run

    def opened():
        page.extras = [*page.extras, *[(f"{m} Most efficient for simpler tasks", 500, 300 + 50 * n, choose("model", m))
                                       for n, m in enumerate(offers)],
                       ("Effort High", 500, 500, lambda: page.extras.extend(
                           (e, 300, 300 + 50 * n, choose("effort", e)) for n, e in enumerate(("Low", "Medium", "High")))),
                       ("More models", 500, 550, lambda: page.extras.extend((m, 300, 500 + 50 * n, choose("model", m)) for n, m in enumerate(deeper)))]
    closed()
    return state


def test_the_model_is_learned_and_chosen_again(make):
    desk = FakeDesktop()
    desk.open("https://claude.ai/new")
    state = with_models(desk.pages[1])
    me, rec = person(desk)
    desk.hit = {"name": "Sonnet 5.6 High", "x": 860, "y": 770}
    rec.handle("mouse_down")
    desk.hit = {"name": "Opus 5.6 Most efficient for simpler tasks", "type": 50011}
    rec.handle("mouse_down")
    state["model"] = "Opus 5.6"
    desk.pages[1].extras = [("Opus 5.6 High", 850, 755, None)]
    me.write("hi")
    me.enter()
    me.wait()
    got = me.done()
    assert [s["kind"] for s in got] == ["open", "model", "send", "read"] and got[1]["model"] == "Opus 5.6" and got[1]["effort"] == "High"
    again = FakeDesktop()
    states = []
    again.on_open = lambda p: states.append(with_models(p, "Haiku 5.5 Low"))
    r = make(again)
    finish(r, r.add("again", got))
    assert states == [{"model": "Opus 5.6", "effort": "High"}]


def test_a_deeper_menu_and_a_model_that_is_not_there(make):
    states = []
    desk = FakeDesktop()
    desk.on_open = lambda p: states.append(with_models(p))
    r = make(desk)
    page = {"kind": "open", "what": "https://claude.ai/new", "window": "C"}
    finish(r, r.add("deep", [page, {"kind": "model", "window": "C", "model": "Haiku 5.5"}]))
    assert states[0]["model"] == "Haiku 5.5"
    from nyenz_agent import models

    assert "Haiku 5.5" in models.known("claude.ai")["claude.ai"]
    bad = r.add("none", [page, {"kind": "model", "window": "C", "model": "Fable 5.2"}])
    assert "may not have it" in stuck(r, bad)
    r.reply(bad, "skip")
    finish(r, bad)


def test_a_button_without_a_name_is_found_by_its_look(make):
    desk = FakeDesktop()
    desk.open("shop")
    spot = {"x": 10, "y": 20, "w": 1000, "h": 800, "px": 5, "py": 6, "pic": "aGk="}
    got = shown(desk, ("click", "", {"press": True, "spot": spot, "near": "Nyenz"}))
    assert got[1] == {"kind": "button", "what": "Nyenz", "spot": spot, "window": "shop"}
    desk.on_open = lambda p: setattr(p, "extras", [("Nyenz settings", 0, 0, None), ("the one", 300, 300, lambda: None)])
    desk.find_picture = lambda hwnd, s: (320, 310) if s == spot else None
    r = make(desk)
    finish(r, r.add("again", got))
    assert desk.pages[2].clicked == ["the one"]

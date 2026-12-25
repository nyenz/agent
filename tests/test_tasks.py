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
    desk.on_open = lambda p: setattr(p, "answer", lambda _q: "You've reached your free message limit. Try again at 5 PM.")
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

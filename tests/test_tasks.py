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
    run = finish(r, r.add("ask", steps.chat_steps(plan("same", 1))), "failed")
    assert "website's own limit" in run["error"]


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
    run = finish(r, r.add("ask", steps.chat_steps(plan("same", 1))), "failed")
    assert "password" in run["error"] and desk.pages[1].draft == ""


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
    run = finish(r, r.add("x", [{"kind": "do", "text": "open missing"}]), "failed")
    assert "can't find an app" in run["error"]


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
    run = finish(r, r.add("x", [{"kind": "do", "text": "Go to the end"}]), "failed")
    assert "stronger brain" in run["error"] and len(desk.pages[1].clicked) <= 3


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

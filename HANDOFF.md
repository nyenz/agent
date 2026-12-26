# Handoff: Nyenz Automation Agent

For a new chat that continues this work. The code is the truth; correct this file when it differs.

**Owner:** Nyenz (Nyende David). A beginner who wants simple English, short answers, finished work. Claude commits, pushes, waits for the checks and merges. No update may ever break the app or lose data.

## Why it was rebuilt (December 2026)

The old app (FanOut, 0.2.x) controlled its own browser from the inside. Chat sites kept asking "Verify you are human" and he could not get past it, so it was unusable. Version 1.0 works like Freefall and OpenAI's Skydive: the real screen, mouse, keyboard and his own browser.

## Parts

| File | Job |
|---|---|
| `nyenz_agent/freefall/` | Freefall's code: command language, safety gate, Windows input, Esc twice. Don't edit; see its README |
| `desktop/win.py` | Windows, UI Automation reading, pictures, clipboard, lock, keep awake |
| `reading.py` | Human checks, taking the answer out of a page, knowing when it is finished |
| `steps.py` | The fixed steps and the Chats page plan |
| `agent.py` | The AI step. Small models get a grammar: they can only name controls that exist |
| `care.py` | Something unexpected: harmless pop-ups, one look by the brain, then the person |
| `learn.py` | Watching the person do a job once (`Recorder`), and keeping the way the AI did one. Both make ordinary saved tasks |
| `runner.py` | The queue, saved after every step; asking the person; parking; power cuts |
| `brains.py`, `local_ai.py` | Online brains; model download and the llama.cpp engine |
| `speedtest.py` | Five jobs with known answers |
| `api.py`, `shell.py`, `ui/` | Screen requests; window and tray icon; the pages (`kit.js` holds every shared piece) |
| `updater.py`, `packaging/agent.iss` | Updates with a safety copy, a self-test and going back by itself |

## Rules that must stay

- The agent never clicks, solves or hides from a human check. It calls the person.
- It never types in password boxes. Nothing goes online before he turned that on.
- Failures are shown in plain words, never hidden.
- Identity: a dispatcher's desk. Petrol is the live screen, yellow means "the agent is here" or the one main button; slab letters. The layout comes from the job: live screen, step track, path between chats, command bar. He does not want his other apps' colours copied here.
- Design: shared pieces only, no browser-default controls, no underlined words, presets instead of colour choices.
- Name: people see **Nyenz Automation Agent**. Hidden names stay: AppId, the `FanOut` folder, `NyenzAgent.exe`, `%APPDATA%\NyenzAgent`, and the `FanOut-Setup-` file. Change one and updates break or data is lost. Each release also has the same installer as `Nyenz-Automation-Agent-Setup-`.

## The plan (agreed with him, December 2026)

Done in 1.3: checked actions and Enter, status bar, handing steps over, Copy button, profiles, places, notes, pop-ups.

Done in 1.4: Show me once, Remember this way, tasks started by their words.

Done in 1.5: Accounts (`accounts.py`, one card per site), Sign in / Sign out steps, limit timers, Laptop page (`laptop.py`).
How signing in is made likely to work: a profile per account needs no signing in at all; a shared one goes menu, then the site's sign-out page, then the person. Gemini opens with `?authuser=gmail` and never signs out. Never hop between free accounts to get around a limit.

Done in 1.6 (1.5 was never published by itself): tasks side by side (`Runner.take` / `let_go` and `ctx.away()`: only the task that has the screen may click or type), quiet presses (`press_quietly`), attach / download / save as a file, side panel, "Remember what I did" (`Runner._keep_how`, `Api.keep_mine`).

Done in 1.7: talking to it (`voice.py`, whisper.cpp through `pywhispercpp`, run as `NyenzAgent.exe --write-down` so its memory is free again at once). No test machine has a microphone, so the microphone itself is only tested by him.

Done in 1.8: the recorder keeps the meaning, not the clicks (`learn.py`: `_from_chat`, `_take`, `_answered`), model and effort (`models.py`), buttons by their look (`desktop/looks.py`), the small bar over everything (`floating.py`, `ui/bar.*`).

Done in 1.9: work in the background (`background.py`, `addon/`). `BackgroundDesk` has the same words as the real desktop, so all steps run on both. The add-on asks `http://127.0.0.1:47615` for work, with a secret from its own `config.json`; it can do only what `DO` in `worker.js` lists. Its folder is `Browser add-on` in the app's data folder, so an app update never breaks it; a new add-on version reloads itself. Raise `version` in `addon/manifest.json` when its files change. `tests/test_addon.py` uses the real add-on in real Chrome.

**Now**
- His own test of everything on his laptop. Never tested here: Brave, the real ChatGPT / Claude / Gemini pages (their menus and sign-out pages), his microphone.

**Later**
- Optional bigger brain (Qwen 3.5 9B).
- After his own test of everything, the first real job: carry one Nyenz Auto-Edit prompt to Claude and paste the answer back.

## Shipping a change

1. Change, then raise `__version__` and add a section to `CHANGELOG.md`.
2. Pull request. CI tests on Linux and on a real Windows desktop, installs the setup file, updates it, breaks an update and checks it goes back.
3. Merge. `release.yml` sees the new number on main, builds, tests and publishes it by itself (he agreed to this on 25 December 2026). A merged version goes straight to his laptop, so merge a raised version only when all checks are green. Without a new number nothing is published.

## Not proven yet

- His own laptop: Iris Xe speed, Brave, and the real chat sites. CI has no graphics chip and no accounts.
- The online brains with a real key.

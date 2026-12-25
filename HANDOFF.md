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

**1.5**
- Account list: name, site, browser profile, "signs in with" Google account, free or paid. No passwords.
- Preset steps: Sign in (Continue with Google, choose the account, check the name), Sign out, Switch account, Ask in a new chat. First check "already signed in to the right account? Skip". ChatGPT first, then Claude; Gemini switches accounts, it never signs out, because that signs the whole profile out of Google. Passwords, codes and human checks are always his.
- Limit timers: read the reset time a site shows, keep the clock time, remind him (also after a restart). Never hop between free accounts to get around a limit; offer waiting, his paid account or another service.
- Laptop tab: processor, memory, graphics, disk, programs heaviest first in plain words, and the space this app uses. Looks only; closes nothing by itself.
- Copy from a side panel (Claude artifacts), uploading and saving files.
- Collect whichever chat finishes first; do another task while one waits.

**Later**
- Learn from "I did it": watch what he does when he takes over a failed step, and offer to keep it.
- Pressing through UI Automation without moving the mouse; a countdown before it takes the mouse.
- Talking to it (speech to text on the laptop). Optional bigger brain (Qwen 3.5 9B).
- First real job: carry one Nyenz Auto-Edit prompt to Claude and paste the answer back.

## Shipping a change

1. Change, then raise `__version__` and add a section to `CHANGELOG.md`.
2. Pull request. CI tests on Linux and on a real Windows desktop, installs the setup file, updates it, breaks an update and checks it goes back.
3. Merge. `release.yml` sees the new number on main, builds, tests and publishes it by itself (he agreed to this on 25 December 2026). A merged version goes straight to his laptop, so merge a raised version only when all checks are green. Without a new number nothing is published.

## Not proven yet

- His own laptop: Iris Xe speed, Brave, and the real chat sites. CI has no graphics chip and no accounts.
- The online brains with a real key.

# Nyenz Automation Agent

An agent for Windows that works your real screen. It opens windows, asks your AI chats, copies answers from one to the next, and does small jobs you describe in your own words. It uses your own browser, where you are signed in already.

## Install

1. Open the [Releases page](https://github.com/nyenz/agent/releases/latest) and click **Nyenz-Automation-Agent-Setup-x.y.z.exe**. (The FanOut-Setup file beside it is the same thing. Installed apps use it to update themselves.)
2. Double-click it in your **Downloads** folder.
3. If a blue box appears, press **More info**, then **Run anyway**. It shows because the installer has no paid certificate.
4. Press **Install**. The app opens by itself.

It replaces the old version. Answers saved by the old version stay in `%APPDATA%\FanOut`, and the Answers page can open them.

**Updates** install by themselves when no task is open. The version you have is copied aside first. If the new one fails its test, the old one comes back by itself.

## The pages

| Page | What it is for |
|---|---|
| Desk | Your screen in small, where the agent works, the steps, its questions, and the line of tasks |
| Chats | Ask up to 6 chats the same question, ask each its own, or pass answers from one chat to the next for several rounds |
| Saved tasks | Build a task from steps once, then start it with one press |
| Answers | Everything the tasks brought back, side by side |
| AI brain | Download the free AI for this laptop, add free online brains, test their speed |
| Settings | Look, start with Windows, keep awake, updates |

The bar at the bottom of every page is where you say what to do. The line above it always says what is happening now.

## When a step doesn't work

The task waits and asks you. **I did it**: you did the step by hand and it goes on. **Try again**. **Skip this step**. You can also press a coming step on the Desk and choose to do it yourself.

## Teach it a job

- **Show it once:** Saved tasks, **Show me once**. Do the job in your other windows, come back and press **I am done**. Look through the steps, give it a name, save.
- **Keep what worked:** when the brain finished a job, press **Remember this way**.

Then write its name in the bar at the bottom to do it again. Passwords are never read or kept.

## Accounts and limits

On **Accounts**, add each account with its Gmail and browser profile. Best: a browser profile for each account, signed in once. When a site says an account is used up, the app keeps the time, goes on by itself then and tells you.

## Talking to it

Press the microphone in the bar and speak English. The first time it asks to download the hearing part (190 MB). Speech is turned into text on the laptop.

## Work in the background

A task can work in web pages of its own while you use the laptop. Add the small add-on once to each browser profile: Settings, Work in the background, shows the steps.

## Browser profiles

Write: `open all my Brave profiles`, `open Brave profile Claude at chatgpt`, or `how many Brave profiles do I have`.

## When a page asks "Verify you are human"

The agent stops, brings that window forward and tells you. **You** click the box. It goes on by itself as soon as the page lets you in. It never clicks or solves such a check. The same happens when a page wants you to sign in.

## The AI brain

Simple commands (`open Notepad`, `scroll down`, `press ctrl+t`, `type good morning`), the Chats page and fixed steps need no AI. For other jobs:

- **On this laptop:** Qwen 3.5 (0.7, 1.9 or 3.4 GB, downloaded once). It must run on the graphics chip unless you allow the processor. Private and free.
- **Online:** Gemini Flash-Lite or Gemma 4 through OpenRouter, with your own free key. Off until you turn it on, because text and pictures of the window in use go to that company. When one reaches its limit, the next is used, then the laptop.

## Safety

- **Esc twice** stops the task at once.
- When you touch the mouse or keyboard, it waits until you stop.
- In AI jobs it asks before sending, deleting, paying and the like, and refuses commands that harm the computer.
- It never types in password boxes. Keys are locked with your Windows account.
- It can't work while the laptop is locked. It waits and goes on when you unlock.
- After a power cut it goes on from the same step. If the cut came right after pressing Send, it asks first, so nothing is sent twice.

Some websites don't allow automated use. Check their terms and keep the volume low: you are responsible for your accounts.

## For developers

```
pip install -r requirements.txt pytest ruff playwright
python app.py                       # Windows
python tests/devserver.py 8765      # the screens on a pretend computer, any system
python -m pytest                    # NYENZ_AGENT_REAL=1 also runs the tests that move the real mouse
pwsh packaging/build_windows.ps1    # the installer
```

See [HANDOFF.md](HANDOFF.md) for how it is put together. Licence: MIT. Contains [Freefall](https://github.com/walidboulanouar/freefall) (MIT), [llama.cpp](https://github.com/ggml-org/llama.cpp) (MIT), IBM Plex fonts (OFL) and Lucide icons (ISC).

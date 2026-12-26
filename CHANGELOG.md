# Changelog

All notable changes. Newest first. Format follows [Keep a Changelog](https://keepachangelog.com/).

## [1.9.0] - 2026-12-26

### Added
- **Work in the background**: a task can work in web pages of its own while you use the laptop, also when it is locked. No mouse, no keyboard, and your copied text stays yours. Choose it on a saved task or on the Chats page. What you showed once works both ways.
- It needs a small add-on in the browser profile, added once for each profile: Settings, Work in the background, shows the steps. The add-on talks to this app on this laptop only.
- When a page needs you (a human check, a sign-in), the small bar has **Show the page**.

## [1.8.0] - 2026-12-26

### Added
- **Show me once understands what you do**: asking a chat, waiting for its answer, copying that answer (or its code, its side panel, or your own message) and pasting it. A pasted answer stays "the answer", so next time the new one is used. It waits for each answer by itself.
- **Small floating bar** while you show a job: Start, Pause, Undo and Stop. The app steps aside, nothing is watched before Start, and you can drag the bar.
- **My questions over everything**: when I need you and the app is not in front, the small bar asks you there. A switch in Settings turns it off.
- **Model and effort** for every chat and task, such as Sonnet 5.6, High. The app checks it on the page and changes it when needed. Showing a job learns the model too.
- **Buttons without a name** are found again by their look.
- Right-click and Paste or Copy are understood.

### Fixed
- Short answers were not recognised by the Copy button.
- The line at the bottom showed "[object Object]" beside the time.

## [1.7.0] - 2026-12-25

### Added
- **Talking to it**: press the microphone in the bar and say what it should do, in English. It stops by itself when you are quiet, and the words appear in the bar so you can check them before you press Do it. Everything stays on the laptop: one download of 190 MB (AI brain page), then no internet is needed. The recording is deleted at once.

## [1.6.0] - 2026-12-25

### Added
- **Two tasks at once**: while one task waits for an answer, the next one starts. Only one ever has the mouse, and each finds its own windows again. A switch in Settings turns it off.
- **Leave me the mouse**: while you use the mouse, buttons are pressed through Windows, without moving it, where that works. When it needs the mouse for longer it tells you.
- **Remember what I did**: when you take over a step in a saved task, the app looks how you do it and offers to do it that way next time.
- **Files**: new steps to attach files to a chat, to download a file and wait for it, and to save an answer as a file. An older file is never written over.
- **Side panel**: "Wait for the answer" can take what a side panel holds, such as a page Claude made.
- **Accounts page**: add as many accounts as you have, with the site, Gmail, free or paid, and browser profile. New steps **Sign in** and **Sign out**, and the Chats page can use an account. Accounts that share a browser profile are changed by signing out and in with Google. Passwords, codes and Google's own questions stay yours.
- **Limit timers**: when a site says an account is used up, the time is read ("resets 3 PM", "Monday at 9 AM", "in 2 hours"), shown on the account, and the task goes on by itself then. The rest of the task is done first. You are told when an account should be ready, also after the laptop was off.
- **Laptop page**: how full the laptop is in one sentence, processor, memory, graphics chip, disk, the programs heaviest first, and what this app takes on the disk. The status bar says so when the memory is almost full.

### Fixed
- A window that hangs over the edge of the screen is moved back inside before anything is pressed in it.
- Enter counts as working only when the page itself changes, not when the browser changes its own buttons.

## [1.4.1] - 2026-12-25

### Fixed
- An update can no longer wait for ever: a new version that gets stuck in its own test is taken back, just like one that fails.

### Changed
- New versions are published by themselves once all tests on GitHub have passed.

## [1.4.0] - 2026-12-25

### Added
- **Show me once** (Saved tasks): do a job yourself while the app watches. It writes the steps: windows, web pages with their browser profile, buttons by name, text, copying and pasting. You look through them, give a name and save. It never reads passwords; those become a step you do yourself.
- **Remember this way**: when the brain finished a new job, keep how it did it. Next time the same words use those steps, without thinking.
- Write the name of a saved task, or the other words you gave it, in the bar at the bottom to start it.
- New step: **Type in a box**, by the box's name. Copy can take what a Copy button copied. Press a button can take the last one of several.

### Fixed
- After Enter the app also looks at the text of the page, and it never sends a second time by itself.

## [1.3.0] - 2026-12-25

### Added
- **A status bar on every page**: working, paused, waiting for you, finished or stopped, with the step, the reason and the time.
- **A problem no longer ends a task.** The app closes known pop-ups, lets the brain look at the screen once, and then asks: I did it, Try again, or Skip this step.
- **Do steps yourself.** Press a coming step on the Desk and choose who does it.
- **Browser profiles by command**: "open all my Brave profiles", "open Brave profile Claude at chatgpt", "how many profiles do I have". The Chats page can make one chat for each profile.
- New steps: **Press a button** and **Close pop-ups**. Steps can carry a note about what to do when something unexpected happens.
- More places for windows: quarters, thirds, and sharing the screen or half of it evenly.

### Improved
- Answers are taken with the page's own **Copy** button, so tables and code stay intact. A step can take only the code.
- Waiting for a chat: it learns how long each site takes, presses Continue generating, and tries again once after an error of the site.
- **Enter is checked.** "Type ... and press Enter" is one command, search boxes get Enter by themselves, and the same words are never typed twice.

## [1.2.1] - 2026-12-22

### Improved
- Much less work when there is nothing to do. The screens get a few bytes when nothing changed, and nothing is read while the window is closed or minimised.
- Saved keys, the model files and the names of open programs are looked up when they change, not more than once a second.
- With an online brain, every step reads the window once instead of twice.
- Every version is now weighed on a real Windows machine, and one that got heavy when idle is refused.

## [1.2.0] - 2026-12-22

### Changed
- **The app is now called Nyenz Automation Agent**: window, top bar, tray icon, messages, shortcuts, the Apps list, Task Manager and the guides. It installs over the version you have. Your tasks, answers, keys and downloaded AI stay where they are.

### Fixed
- On a small screen the window could open partly off the screen, with the command bar hidden under the taskbar. It now always opens fully in view.

## [1.1.0] - 2026-12-22

The app gets its own identity: a dispatcher's desk.

### Changed
- **Desk** replaces the Work page. It shows your screen in small, with the real windows in their real places, and a yellow pointer where the agent is working. The steps of the task run underneath as a track. Questions for you appear in the middle of it.
- **One command bar** at the bottom of every page: write what to do from anywhere and press Enter.
- **Chats** are drawn as the path the words travel. Each chat says where its answer goes next.
- **Saved tasks** and **Answers** have a fixed list on the left and the work on the right. Answers stand side by side.
- **AI brain** shows who is asked first and who takes over, with the speed test numbers on each brain.
- New colours (petrol and signal yellow), letters and logo. Three finished looks: Dispatch, Night shift, Plum and lime.

## [1.0.0] - 2026-12-22

A new agent in place of the old one. It works your real screen and your own browser.

### Added
- **Your own browser.** Chats open in the Brave, Chrome, Edge or Firefox you already use, with the account you choose. If a page asks "Verify you are human", you click it and the agent goes on by itself.
- **Chats:** the same question to up to 6 chats, a question each, or answers passed from chat to chat for up to 10 rounds.
- **Work:** say what to do in your own words. Simple commands need no AI.
- **Saved tasks:** build a task from steps and start it with one press.
- **AI on this laptop:** Qwen 3.5 in three sizes, downloaded once, on the graphics chip. **Online:** Gemini and OpenRouter with your own free key.
- **Speed test** that shows how fast each brain is and how often it is right.
- Works beside the clock, starts with Windows if you want, keeps the laptop awake while working, and goes on after a power cut.
- Esc twice stops everything. It waits while you use the mouse, and asks before sending, deleting or paying in AI jobs.
- Three finished looks: Cream and navy, Graphite night, Forest and gold.
- Updates keep a copy of the version you have and put it back if the new one fails its test.

### Changed
- The old browser-controlling app is gone. Its saved answers are kept and can be opened from the Answers page.
- Windows only for now.

### Known limits
- Not yet tried on the owner's laptop, on real chat sites or with real online keys.
- It can't work while the laptop is locked.

## [0.2.1] - 2026-11-27

Compatibility mode for sites that ask you to prove you are human.

### Added
- **Compatibility mode** (Settings, on by default): each app-managed window now starts as an ordinary browser with its own profile folder and a control port on this computer only. You log in by hand, then FanOut connects to the running window and does everything it did before (banner, READY, mapping, sending, answers). This lets sites that ask you to prove you are human accept your login instead of looping the check. Nothing is faked or hidden, and FanOut still never solves a check for you.
- If a window can't be opened that way, FanOut opens it the standard way and shows a plain note. Windows that reuse your real Brave profiles keep the standard way (newer browsers ignore the control port there).
- **Updates install by themselves** (Settings, on by default). When the app starts and a new version is out, it downloads the installer, checks its fingerprint, installs it and reopens, with no question asked. It never does this while browser windows are open, it never tries the same version twice on its own, and a problem shows as a line in the green bar (no pop-up). Press **Update now** to try by hand, or untick the box in Settings to be asked first.

### Changed
- **The app is now called Nyenz Agent** (window titles, messages, shortcuts, the Apps list and the docs). The installer upgrades in place and replaces the old FanOut shortcuts. Behind the scenes nothing moved: your data folder is still `FanOut`, the program file is still `FanOut.exe`, and the downloads are still named `FanOut-Setup-...`, so older copies can still find and install this version.
- Closing now asks the browser to quit first (so your login is saved), then ends it, and clears up any leftover FanOut browser by its own port, never your own Brave.

### Known limits
- Compatibility mode opens, attaches to and closes a real Chrome correctly on GitHub's Windows, Mac and Linux machines. It has not yet been tried on a real chat site: a site can still refuse automated use, and FanOut will not try to get around that.
- The Windows installer is built and tested on GitHub's Windows machine on every release. The Mac package failed to build for 0.2.0 (a code-signing error) and is not fixed yet.

## [0.2.0] - 2026-11-27

First published version.

### Added
- Brave profile scan: finds Brave and lists profiles with their real names (a guess, never certainty, for "appears to be running").
- App-managed browser windows, one per account, tiled side by side with a numbered coloured banner; logins are remembered; optional, limited login import (cookies, Preferences, Local State only).
- Chat-box mapping: auto-detect, a visual "click it" picker, a test that types a harmless word and never presses send; mappings saved per account and site.
- Send to all: sends a different prompt to each account at the same time, waits until each answer has finished streaming (text steady and no Stop button), keeps going if one account fails or times out, and stops cleanly on a CAPTCHA or usage limit without trying to get around it.
- Results: side-by-side Compare view, Copy All, export to Markdown and JSON, automatic saving of every run, searchable prompt history, Retry failed, Cancel.
- One-file Windows installer **FanOut-Setup.exe**: installs for your user with no admin password, adds Desktop and Start-menu shortcuts with FanOut's icon, carries its own Chromium, has a normal uninstaller. The installed app updates itself (downloads the new installer, checks its fingerprint, installs quietly, reopens).
- FanOut's own icon on the window, program, installer and shortcuts.
- `--self-test` checks that the built-in browser starts.
- Run-from-source installers for Windows (`INSTALL.bat`, `run.bat`) and Mac/Linux (`install.command`, `run.command`) that install Python if needed, build a private environment, add the browser engine, make a Desktop shortcut, and repair themselves on every launch.
- Updater: checks GitHub Releases, verifies the SHA-256, backs up, installs, restarts, and rolls back automatically on failure. Never runs while browser windows are open.
- Settings screen: timing numbers, Be gentle, update check, repair, open logs and results folders.
- Tests, lint (ruff), CI on Windows/macOS/Linux, PyInstaller specs and a release workflow.

### Fixed (found in a code review before release)
- A site that empties its chat box slowly could get the same prompt twice. FanOut now also counts a new message or the site's Stop button as "sent".
- A problem during a run, a mapping or a pick no longer throws you back to the Scan screen with windows still open. Only a failed window opening goes back, after closing what opened.
- If the browser helper can't start, FanOut says so at once instead of freezing for 10 seconds.
- Saving the question history can no longer stop a run from being sent.
- "Close Brave for me" on Windows now closes only your own Brave, never FanOut's windows.
- Temporary profile copies are deleted after leftover browsers stop, so Windows doesn't leave them behind.
- Updates only download from https addresses.

### Known limits
- Automated tests (including window tests and a start-up check) pass on Windows, macOS and Linux CI machines. The waiting-for-answers engine was run in a real Chrome against local pretend chat pages.
- Not yet tried with real Brave or real chat sites.
- The Windows installer was installed, opened, updated and uninstalled on GitHub's Windows test machine, not yet on a home PC. The Mac and Linux packaged builds are not tested.

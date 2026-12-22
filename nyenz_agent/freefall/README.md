# Freefall code inside Nyenz Automation Agent

Copied from https://github.com/walidboulanouar/freefall (commit 67d3757, 18 Dec 2026), MIT licence, see `LICENSE`.
Only the parts Nyenz Automation Agent uses are here: the command language, instant commands, safety gate, Windows mouse and
keyboard, the Esc-twice stop, and screen geometry. The one edit: `act/interrupt.py` takes its tag from `_win32.py`.
Nothing here downloads or calls anything by itself.

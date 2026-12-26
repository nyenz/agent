"""Understanding page text: is a human check on screen, has the answer finished, which part is the answer."""

from __future__ import annotations

import re

# Pages (not conversations) that wait for a person. The agent never touches these: it calls the person.
_CHECK_TITLE = re.compile(r"^\s*(just a moment|attention required|are you a robot|robot check|security check|verify you are human)", re.I)
_CHECK_TEXT = re.compile(
    r"verify (?:that )?you(?:'| a)re (?:a )?human|confirm (?:that )?you(?:'| a)re (?:a )?human|i(?:'| a)m not a robot"
    r"|checking if the site connection is secure|performing security verification|needs to review the security of your connection"
    r"|prove (?:that )?you(?:'| a)re (?:a )?human|press (?:&|and) hold|complete the (?:security check|captcha)"
    r"|unusual traffic from your|let(?:'|\u2019)s confirm you are human",
    re.I,
)
_CHECK_WIDGET = re.compile(
    r"cloudflare security challenge|verify you are human|i(?:'| a)m not a robot|recaptcha|hcaptcha|captcha challenge|security challenge", re.I
)
_SIGN_IN = re.compile(r"\b(log ?in|sign ?in|continue with google|create (?:an )?account|enter your password)\b", re.I)
_LIMIT = re.compile(
    r"(?:reached|hit|exceeded) (?:your|the) [\w\s'-]{0,40}limit|too many requests|limit (?:will )?resets? (?:at|in)|out of (?:free )?messages"
    r"|(?:usage|message|session|weekly|daily|\d+[- ]?hour) limit (?:reached|resets)|(?:reached|hit) (?:our|your) limit",
    re.I,
)
CHECK_PAGE_CHARS = 1500  # a real check page is short; a long conversation may simply mention these words


def human_check(title: str, text: str, widgets: list[str] = ()) -> bool:
    """True when the window shows a 'prove you are human' step."""
    text = text.replace("\u2019", "'")
    if _CHECK_TITLE.search(title or ""):
        return True
    if any(_CHECK_WIDGET.search(w or "") for w in widgets):
        return True
    return len(text) <= CHECK_PAGE_CHARS and bool(_CHECK_TEXT.search(text))


def sign_in_page(text: str) -> bool:
    return bool(_SIGN_IN.search(text[:4000]))


def limit_message(answer: str) -> str:
    """The site's own 'you reached your limit' line, or ''."""
    if len(answer) > 900:
        return ""
    for line in answer.splitlines():
        if _LIMIT.search(line):
            return line.strip()[:200]
    return ""


def new_limit(before: str, now: str) -> str:
    """A limit notice that came up anywhere on the page since the question was sent. '' when there is none."""
    old = set(_lines(before))
    for line in _lines(now)[-40:]:
        if line not in old and len(line) < 300 and _LIMIT.search(line):
            return line[:200]
    return ""


def _lines(text: str) -> list[str]:
    out = [re.sub(r"[ \t\u00a0\u200b\ufffc]+", " ", line).strip() for line in text.replace("\r", "\n").split("\n")]
    return [line for line in out if line]


def extract_answer(before: str, after: str, question: str) -> str:
    """The new answer on a chat page.

    `before` is the page text just before sending, `after` is now. The answer starts after the last place the
    question appears; the lines at the end that were there before too (menus, notices) are cut off.
    """
    old, new = _lines(before), _lines(after)
    asked = _lines(question)
    start = 0
    if asked:
        flat = re.sub(r"\W+", "", " ".join(asked)).lower()
        for i in range(len(new) - 1, -1, -1):
            joined = ""
            for j in range(i, min(len(new), i + len(asked) + 6)):
                joined += re.sub(r"\W+", "", new[j]).lower()
                if flat and joined == flat:
                    start = j + 1
                    break
                if not flat.startswith(joined):
                    break
            if start:
                break
    if not start:  # the site doesn't repeat the question: keep what was not there before, from the first change
        while start < min(len(old), len(new)) and old[start] == new[start]:
            start += 1
    end = len(new)
    tail = len(old)
    while end > start and tail > 0 and new[end - 1] == old[tail - 1]:
        end -= 1
        tail -= 1
    seen = set(old)
    while end > start and new[end - 1] in seen and len(new[end - 1]) < 80:
        end -= 1
    return "\n".join(trim_buttons(new[start:end])).strip()


_NOISE = re.compile(
    r"^(copy|copy code|edit|retry|share|like|dislike|good response|bad response|read aloud|regenerate|stop|stop generating|stop responding"
    r"|thinking\.*|send|export|sources|\d+ ?/ ?\d+|just now|(?:\d+|a|an) (?:second|minute|hour|day)s? ago)$",
    re.I,
)


def trim_buttons(lines: list[str]) -> list[str]:
    """Drop button words such as 'Copy' and 'Retry' from both ends of an answer."""
    start, end = 0, len(lines)
    while start < end and _NOISE.match(lines[start]):
        start += 1
    while end > start and _NOISE.match(lines[end - 1]):
        end -= 1
    return lines[start:end]


class AnswerWatch:
    """Decides when a streaming answer has finished: there is text, it has stopped changing, and no Stop button shows."""

    def __init__(self, before: str, question: str, quiet: float = 4.0) -> None:
        self.before, self.question, self.quiet = before, question, quiet
        self.answer = ""
        self.changed_at: float | None = None

    def feed(self, page: str, busy: bool, now: float) -> bool:
        answer = extract_answer(self.before, page, self.question)
        if answer != self.answer or self.changed_at is None:
            self.answer, self.changed_at = answer, now
            return False
        return bool(answer) and not busy and now - self.changed_at >= self.quiet


_STOP = re.compile(r"^(stop|stop (?:generating|streaming|responding|response|answering|message)|cancel response)\b.{0,20}$", re.I)


_COPY = re.compile(r"^copy(?: (?:response|message|answer|text|to clipboard))?$", re.I)
_MORE = re.compile(r"^continue (?:generating|response|writing)$", re.I)
_BROKE = re.compile(
    r"something went wrong|network error|error (?:generating|occurred)"
    r"|(?:couldn(?:'|\u2019)t|unable to|failed to) (?:generate|complete|load) (?:a |the )?(?:response|answer|message)", re.I)
_RETRY = re.compile(r"^(retry|try again|regenerate(?: response)?)$", re.I)


def is_copy_button(name: str) -> bool:
    return bool(_COPY.match((name or "").strip()))


def is_continue_button(name: str) -> bool:
    return bool(_MORE.match((name or "").strip()))


def is_retry_button(name: str) -> bool:
    return bool(_RETRY.match((name or "").strip()))


def broke(answer: str) -> bool:
    """The site's own 'something went wrong' instead of an answer."""
    return len(answer) < 300 and bool(_BROKE.search(answer))


def same_answer(copied: str, read: str) -> bool:
    """Is what the Copy button gave the answer that was read on the page? Formatting signs and link addresses may differ."""
    a, b = (re.findall(r"\w+", re.sub(r"https?://\S+", " ", t).lower()) for t in (copied, read))
    if not a or not b:
        return False
    have, shown = set(a), set(b)
    if sum(w in have for w in b) >= 0.8 * len(b) and 0.6 * len(b) <= len(a) <= 1.6 * len(b) + 12:
        return True
    # a short answer: what the page writes beside it ("just now", "Retry") is a big part of what was read
    return len(b) < 40 and len(a) >= 0.5 * len(b) and sum(w in shown for w in a) >= 0.9 * len(a)


def squash(text: str) -> str:
    """Only letters and digits, to compare words that were copied, typed or read."""
    return re.sub(r"\W+", "", text).lower()


def code_only(answer: str) -> str:
    """The code blocks of a copied answer, without the ``` lines. '' when there are none."""
    return "\n\n".join(m.strip("\n") for m in re.findall(r"^[ \t]*```[^\n]*\n(.*?)^[ \t]*```", answer.replace("\r\n", "\n"), re.S | re.M))


def is_stop_button(name: str) -> bool:
    return bool(_STOP.match((name or "").strip()))

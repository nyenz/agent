import os
import sys
import time
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parent.parent)]


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch, request):
    monkeypatch.setenv("NYENZ_AGENT_HOME", str(tmp_path / "home"))
    for name, given in (("NYENZ_AGENT_MODELS", "CI_MODELS"), ("NYENZ_AGENT_ENGINE", "CI_ENGINE")):
        if os.environ.get(given) and "test_windows" in str(request.node.fspath):
            monkeypatch.setenv(name, os.environ[given])
        else:
            monkeypatch.delenv(name, raising=False)
    return tmp_path / "home"


@pytest.fixture
def make(home):
    """make(desk, replies) -> a running Runner. Closed at the end."""
    from fakes import FakeBrain

    from nyenz_agent.brains import Brains
    from nyenz_agent.runner import Runner
    from nyenz_agent.store import Settings

    made = []

    def build(desk, replies=(), start=True):
        settings = Settings()
        brains = Brains(settings, None)
        brains.local = FakeBrain(replies)
        r = Runner(desk, brains, settings, watch_input=False, speed=0.05)
        r.told = []
        r.notify = lambda title, text: r.told.append(text)
        if start:
            r.start()
        made.append(r)
        return r

    yield build
    for r in made:
        r.closing = True
        r.stop_flag.set()
        r.wake.set()
        if r.thread.is_alive():
            r.thread.join(5)


def wait_for(test, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.02)
    raise AssertionError("waited too long")

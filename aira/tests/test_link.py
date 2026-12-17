"""AIRA Mini -> big AIRA: only his own requests that are hers go, over her private socket, and her answer is said."""

import asyncio
import json
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from freefall import aira_link  # noqa: E402


@pytest.mark.parametrize(
    "said",
    [
        "remind me in two minutes to drink water",
        "Please set a reminder for 6 pm",
        "send a WhatsApp message to Ravi saying I'm late",
        "message mom that I reached",
        "what's on my calendar tomorrow",
        "add milk to my shopping list",
        "remember that my passport number is in the blue file",
        "did I take my medicine?",
        "how much did I spend this week",
        "ask AIRA to plan my day",
        "what's the weather in Bangalore",
    ],
)
def test_her_requests_go_to_her(said):
    assert aira_link.is_hers(said), said


@pytest.mark.parametrize(
    "said",
    [
        "open Notes",
        "scroll down",
        "click the blue button",
        "open my calendar",
        "type hello world",
        "search for weather in Bangalore",
        "go to youtube.com",
        "what's on the screen",
        "close this tab",
        "Reply to Bob: on my way",  # typing in the chat app on screen is Mini's
        "",
    ],
)
def test_screen_requests_stay_with_mini(said):
    assert not aira_link.is_hers(said), said


def test_spoken_answers_are_plain_and_short():
    assert aira_link.spoken("**Done.** I set a reminder for `6 pm`.") == "Done. I set a reminder for 6 pm."
    long = "First sentence here. " * 40
    out = aira_link.spoken(long, 100)
    assert len(out) <= 100 and out.endswith(".")


def short_dir():
    # A unix socket path must be short (104 bytes on macOS).
    return Path(tempfile.mkdtemp(prefix="am"))


def test_ask_sends_his_words_with_the_token_and_returns_her_answer():
    d = short_dir()
    (d / "token").write_text("t0k3n\n")
    seen = []

    async def handle(reader, writer):
        seen.append(json.loads(await reader.readline()))
        writer.write(b'{"ok": true, "text": "Okay, I will remind you at 6."}\n')
        await writer.drain()
        writer.close()

    async def go():
        server = await asyncio.start_unix_server(handle, path=str(d / "s"))
        async with server:
            return await aira_link.ask("remind me at 6", socket_path=d / "s", token_path=d / "token")

    assert asyncio.run(go()) == "Okay, I will remind you at 6."
    assert seen == [{"token": "t0k3n", "op": "ask", "text": "remind me at 6"}]


def test_ask_says_when_aira_is_not_open_or_refuses():
    d = short_dir()
    with pytest.raises(aira_link.NotRunning):
        asyncio.run(aira_link.ask("x", socket_path=d / "s", token_path=d / "token"))
    (d / "token").write_text("t")
    with pytest.raises(aira_link.NotRunning):
        asyncio.run(aira_link.ask("x", socket_path=d / "s", token_path=d / "token"))

    async def handle(reader, writer):
        await reader.readline()
        writer.write(b'{"ok": false, "error": "unauthorized"}\n')
        await writer.drain()
        writer.close()

    async def go():
        server = await asyncio.start_unix_server(handle, path=str(d / "s"))
        async with server:
            await aira_link.ask("x", socket_path=d / "s", token_path=d / "token")

    with pytest.raises(RuntimeError, match="unauthorized"):
        asyncio.run(go())


class Tasks:
    def __init__(self):
        self.notes, self.finished, self.n = [], [], 0

    def add(self, text, activate=False):
        self.n += 1
        return type("T", (), {"id": self.n, "title": text})()

    def note(self, text, tid):
        self.notes.append((tid, text))

    def done(self, tid):
        self.finished.append(tid)


class Session:
    def __init__(self, mode="background"):
        self.mode, self.tasks, self.user_tasks, self.stopped, self.asked = mode, Tasks(), set(), set(), set()
        self.current = self.job = None
        self.emitted, self.labels = [], []

    def describe(self, t):
        return {"id": t.id, "title": t.title}

    async def publish_tasks(self):
        pass

    async def label(self, text):
        self.labels.append(text)

    async def emit(self, kind, **data):
        self.emitted.append((kind, data))


def test_a_handed_request_is_a_task_that_ends_with_her_answer(monkeypatch):
    monkeypatch.setattr(aira_link, "settings", lambda: {})

    async def fake_ask(text, **k):
        return "Done. I will remind you in **two minutes**."

    monkeypatch.setattr(aira_link, "ask", fake_ask)

    async def go():
        s = Session()
        d = aira_link.maybe_start(s, "remind me in two minutes to drink water")
        await s.job
        return s, d

    s, d = asyncio.run(go())
    assert d == {"id": 1, "title": "remind me in two minutes to drink water"}
    assert s.user_tasks == {1} and s.tasks.finished == [1] and s.current is None
    assert ("say", {"text": "Done. I will remind you in two minutes."}) in s.emitted
    assert s.labels == ["Asking AIRA", "Listening"]


def test_nothing_is_handed_over_when_mini_does_not_act_or_he_turned_it_off(monkeypatch):
    monkeypatch.setattr(aira_link, "settings", lambda: {})
    assert aira_link.maybe_start(Session("dry-run"), "remind me at 6") is None
    assert aira_link.maybe_start(Session("guide"), "remind me at 6") is None
    assert aira_link.maybe_start(Session(), "open Notes") is None
    monkeypatch.setattr(aira_link, "settings", lambda: {"hand_to_aira": False})
    assert aira_link.maybe_start(Session(), "remind me at 6") is None


def test_when_aira_is_closed_he_is_told(monkeypatch):
    monkeypatch.setattr(aira_link, "settings", lambda: {})

    async def closed(text, **k):
        raise aira_link.NotRunning("AIRA is not open on this Mac.")

    monkeypatch.setattr(aira_link, "ask", closed)

    async def go():
        s = Session()
        aira_link.maybe_start(s, "remind me at 6")
        await s.job
        return s

    s = asyncio.run(go())
    assert ("error", {"code": "aira", "message": "AIRA is not open on this Mac."}) in s.emitted
    assert s.stopped == {1} and s.tasks.finished == [1]

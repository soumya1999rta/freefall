"""AIRA Mini hands-free "AIRA, …": only speech that calls her runs; nothing else is planned or sent."""

import asyncio
import json
import math
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from freefall import aira_handsfree as hf  # noqa: E402


def test_her_name_and_the_request_are_split():
    for said, req in [
        ("AIRA, open Notes", "open Notes"),
        ("Hey Aira open Safari.", "open Safari."),
        ("ok ayra: scroll down", "scroll down"),
        ("Ira, what's on my screen?", "what's on my screen?"),
        ("Aira.", ""),
        ("aira", ""),
    ]:
        assert hf.wake_split(said) == (True, req), said
    for said, req in [
        ("Error, open notes.", "open notes."),
        ("Era, open notes.", "open notes."),
        ("Hey Era, scroll down.", "scroll down."),
        ("Hi era, scroll down.", "scroll down."),
    ]:
        assert hf.wake_split(said) == (True, req), said  # "Air-a" as Parakeet writes it
    for not_her in [
        "open Notes",
        "Airport is far",
        "I rang Ravi",
        "the era of AI",
        "hi there",
        "Error. Please restart now.",
        "Era what time is it?",
        "Error,",
        "Error: file not found",
        "Irate customers",
        "Ira's book",
    ]:
        assert hf.wake_split(not_her)[0] is False, not_her


class FakeSession:
    def __init__(self):
        self.heard_texts, self.emitted = [], []
        self.audio, self.transcription, self.live = b"", None, None

    async def heard(self, text):
        self.heard_texts.append(text)

    async def emit(self, kind, **data):
        self.emitted.append((kind, data))


class FakeSTT:
    def __init__(self, texts):
        self.texts = list(texts)

    async def transcribe(self, pcm, rate):
        return self.texts.pop(0)


def tone(seconds, amp=8000):
    n = int(hf.RATE * seconds)
    return struct.pack(f"<{n}h", *(int(amp * math.sin(2 * math.pi * 220 * i / hf.RATE)) for i in range(n)))


def test_only_speech_that_calls_her_runs():
    t = [100.0]
    s = FakeSession()
    h = hf.HandsFree(
        s,
        "parakeet:v3",
        now=lambda: t[0],
        transcriber=FakeSTT(
            [
                "I think the meeting is at five",
                "AIRA, open Notes",
                "AIRA",
                "scroll down",
                "and then lunch",
                "aira",
                "open Mail",
            ]
        ),
    )
    voice = tone(1.0)

    async def go():
        await h.utterance(voice)  # not for her: dropped
        await h.utterance(voice)  # runs "open Notes"
        await h.utterance(voice)  # bare name: listens for 8 s
        await h.utterance(voice)  # ... "scroll down" runs
        await h.utterance(voice)  # not for her again (the 8 s were used)
        await h.utterance(voice)  # bare name
        t[0] += 9  # too late
        await h.utterance(voice)

    asyncio.run(go())
    assert s.heard_texts == ["open Notes", "scroll down"]
    assert [e for e in s.emitted if e[0] == "computer.label.updated"] == [
        ("computer.label.updated", {"label": "AIRA is listening…"})
    ] * 2


def test_silence_is_never_transcribed():
    s = FakeSession()
    h = hf.HandsFree(s, "parakeet:v3", transcriber=FakeSTT([]))  # would fail if asked
    asyncio.run(h.utterance(b"\x00\x00" * hf.RATE))
    assert s.heard_texts == []


def test_it_pauses_for_the_talk_keys_live_mode_and_big_aira(tmp_path, monkeypatch):
    s = FakeSession()
    h = hf.HandsFree(s, "parakeet:v3", transcriber=FakeSTT([]))
    monkeypatch.setattr(hf, "BIG_AIRA_MIC", tmp_path / "mic-owner.json")
    assert not h.paused()
    s.audio = b"x"
    assert h.paused()
    s.audio, s.live = b"", object()
    assert h.paused()
    s.live = None
    owner = tmp_path / "mic-owner.json"
    owner.write_text(json.dumps({"at": time.time()}))
    assert hf.big_aira_listening(owner)
    owner.write_text(json.dumps({"at": time.time() - 30}))
    assert not hf.big_aira_listening(owner)
    assert not hf.big_aira_listening(tmp_path / "missing.json")


def test_the_microphone_stream_runs_whole_utterances(monkeypatch, tmp_path):
    monkeypatch.setattr(hf, "BIG_AIRA_MIC", tmp_path / "none.json")
    s = FakeSession()
    chunk = hf.RATE * 30 // 1000 * 2

    async def mic():
        audio = b"\x00\x00" * (hf.RATE // 2) + tone(1.2) + b"\x00\x00" * hf.RATE
        for i in range(0, len(audio), chunk):
            yield audio[i : i + chunk], hf.RATE

    h = hf.HandsFree(s, "parakeet:v3", chunks=mic(), transcriber=FakeSTT(["Hey AIRA, next tab"]))
    asyncio.run(h.run())
    assert s.heard_texts == ["next tab"]


def test_it_starts_only_when_turned_on_with_a_local_model(monkeypatch, tmp_path):
    monkeypatch.setattr(hf, "SETTINGS", tmp_path / "mini.json")
    monkeypatch.setattr(hf.local_speech, "downloaded", lambda exclude="": "parakeet:v3")
    assert hf.maybe_start(FakeSession()) is None  # off by default
    (tmp_path / "mini.json").write_text(json.dumps({"hands_free": True}))
    monkeypatch.setattr(hf, "settings", lambda path=None: {"hands_free": True})
    monkeypatch.setattr(hf.local_speech, "downloaded", lambda exclude="": None)
    assert hf.maybe_start(FakeSession()) is None  # no speech model on this Mac: never a cloud one

"""AIRA Mini: hands-free "AIRA, …" (owner 2026-12-17: "once I start speaking it should start doing everything").

While it is on (``"hands_free": true`` in ``~/.config/aira-mini/mini.json``), the brain listens on this Mac:

* Speech is found by the energy voice detector (no model, almost no CPU). Only then is the utterance turned into text,
  and only by a speech model ON THIS MAC (Parakeet, Canary or Whisper downloaded in Settings › Voice). Room audio
  never goes to a cloud speech service; with no local model, hands-free does not start.
* "AIRA, open Notes" (also "Hey AIRA", "OK AIRA", and the usual mishearings) runs "open Notes" exactly like a push to
  talk. A bare "AIRA" waits 8 seconds for the request. Anything else is not for her: it is dropped at once, never
  planned, logged or sent.
* It pauses while the talk keys are held, while a spoken request is being transcribed, in Live mode, and while big
  AIRA has the microphone (one listener at a time, so one sentence never gets two answers).
* The speech model is unloaded after 5 quiet minutes (8 GB Mac) and loads again on the next utterance.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import time
from pathlib import Path
from typing import Any, AsyncIterator, Callable

from .audio import local_speech
from .audio.utterance import clean_transcript, heard_speech
from .audio.vad import EnergyVAD

SETTINGS = Path.home() / ".config" / "aira-mini" / "mini.json"
# Big AIRA writes this while its own voice is listening (a time stamp, refreshed every few seconds).
BIG_AIRA_MIC = Path.home() / "Library" / "Application Support" / "AIRA" / "mini" / "mic-owner.json"
RATE = 24000
FOLLOW_S = 8.0
IDLE_UNLOAD_S = 5 * 60

# How Parakeet writes her name (measured 2026-12-17 with four Mac voices): said "Eye-ra" it writes Ira or Aira; said
# "Air-a" it writes Era or Error. Those two are ordinary words, so they count only right before a comma, the way one
# addresses her ("Error, open Notes."): reading an error aloud ("Error. Please restart.") never starts anything, and
# they never arm her alone.
_HEY = r"(?:(?:hey|hi|hello|ok|okay|oh)[\s,]+)?"
WAKE = re.compile(
    r"^\s*" + _HEY + r"(?:aira|ayra|aera|eira|ayira|aaira|ira|irah|iyra)(?![a-z'])[\s,.!?:;-]*",
    re.IGNORECASE,
)
WAKE_WEAK = re.compile(r"^\s*" + _HEY + r"(?:era|error|erra)\s*,\s*", re.IGNORECASE)


def settings(path: Path | None = None) -> dict:
    try:
        d = json.loads((path or SETTINGS).read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def wake_split(text: str) -> tuple[bool, str]:
    """(called her, the request after her name)."""
    m = WAKE.match(text)
    if m:
        return True, text[m.end() :].strip()
    m = WAKE_WEAK.match(text)
    rest = text[m.end() :].strip() if m else ""
    return bool(rest), rest


def big_aira_listening(path: Path | None = None, now: Callable[[], float] = time.time) -> bool:
    try:
        return now() - float(json.loads((path or BIG_AIRA_MIC).read_text()).get("at", 0)) < 10
    except (OSError, ValueError, TypeError, AttributeError):
        return False


class HandsFree:
    def __init__(
        self,
        session: Any,
        spec: str,
        *,
        chunks: AsyncIterator[tuple[bytes, int]] | None = None,
        now: Callable[[], float] = time.monotonic,
        transcriber: Any = None,
    ):
        self.session = session
        self.spec = spec
        self.chunks = chunks
        self.now = now
        self.stt = transcriber or local_speech.LocalTranscription(spec)
        self.armed_until = 0.0
        self.last_speech = now()
        self.handled: list[str] = []  # what was run (tests)

    def paused(self) -> bool:
        s = self.session
        if getattr(s, "audio", None):  # the talk keys are held
            return True
        t = getattr(s, "transcription", None)
        if t is not None and not t.done():
            return True
        if getattr(s, "live", None) is not None:
            return True
        return big_aira_listening()

    async def utterance(self, pcm: bytes) -> None:
        if not heard_speech(pcm, RATE):
            return
        self.last_speech = self.now()
        text = clean_transcript(await self.stt.transcribe(pcm, RATE))
        if not text:
            return
        woke, rest = wake_split(text)
        if woke and rest:
            self.armed_until = 0.0
        elif woke:
            self.armed_until = self.now() + FOLLOW_S
            await self.session.emit("computer.label.updated", label="AIRA is listening…")
            return
        elif self.now() < self.armed_until:
            self.armed_until = 0.0
            rest = text
        else:
            return  # not for her
        self.handled.append(rest)
        await self.session.heard(rest)

    def unload_if_idle(self) -> None:
        if self.now() - self.last_speech > IDLE_UNLOAD_S and local_speech._model is not None:
            with local_speech._lock:
                local_speech._model = None

    async def run(self) -> None:
        from .audio.sources import mic_chunks

        chunks = self.chunks or mic_chunks(rate=RATE)
        vad = EnergyVAD(rate=RATE, max_utterance_s=15.0)
        async for pcm, _rate in chunks:
            if self.paused():
                vad = EnergyVAD(rate=RATE, max_utterance_s=15.0)
                continue
            for ev in vad.feed(pcm, emit_speech=False):
                if ev.kind == "end":
                    try:
                        await self.utterance(ev.pcm)
                    except Exception as exc:  # noqa: BLE001 - one bad utterance never stops listening
                        print(f"hands-free: {type(exc).__name__}", file=sys.stderr, flush=True)
            self.unload_if_idle()


def maybe_start(session: Any) -> asyncio.Task | None:
    """Starts listening when it is turned on and a speech model is on this Mac; else None."""
    if not settings().get("hands_free"):
        return None
    spec = local_speech.downloaded()
    if spec is None:
        return None
    return asyncio.create_task(HandsFree(session, spec).run())

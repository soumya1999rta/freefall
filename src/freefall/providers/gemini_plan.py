"""AIRA Mini: plans with the user's own Gemini plan through the Gemini CLI (`gemini -p`), with no API key.

Read-only like AIRA's own Gemini route: `--approval-mode plan` (it may not change files or run commands), answers
as a stream (`-o stream-json`), one answer per process in an empty private folder. The prompt travels on stdin; the
screen frames are written into that folder and named with `@file`, which is how the Gemini CLI reads pictures; the
folder is removed after the answer.

`gemini-plan:<model>` uses the CLI's own Google sign-in (~/.gemini).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from typing import Any, AsyncIterator, Sequence

from ..types import Frame, Message, ToolSpec
from . import _cliplan as cli
from .base import ProviderError, StreamTiming

MODEL_RE = re.compile(r"^[A-Za-z0-9._\-]{1,80}$")


def argv(binary: str, model: str) -> list[str]:
    a = [binary, "-p", "", "--approval-mode", "plan", "-o", "stream-json"]
    if model and model != "default" and MODEL_RE.match(model):
        a += ["-m", model]
    return a


def stdin_text(messages: Sequence[Message], images: Sequence[Frame], names: Sequence[str]) -> str:
    system, text = cli.prompt_text(messages)
    pics = "\n".join(f"{cli.frame_note(f, i, len(images))} @{n}" for i, (f, n) in enumerate(zip(images, names)))
    parts = [
        "You are the planner inside AIRA Mini, which operates the user's Mac. Do not use any tool; answer with "
        "exactly what the instructions ask for (command lines), nothing else.",
        f"INSTRUCTIONS\n{system}" if system else "",
        f"SCREEN\n{pics}" if pics else "",
        f"REQUEST\n{text}",
    ]
    return "\n\n".join(p for p in parts if p)


def text_of(event: dict) -> str:
    """Assistant text in one stream-json event (the CLI's shapes differ a little between versions)."""
    if event.get("type") == "message" and event.get("role") == "assistant":
        c = event.get("content")
        if isinstance(c, str):
            return c
        if isinstance(c, list):
            return "".join(str(p.get("text", "")) for p in c if isinstance(p, dict))
    return ""


class GeminiPlanProvider:
    """The Gemini plan, through the Gemini CLI."""

    supports_images = True
    supports_audio_in = False
    coordinate_space = "pixels"

    def __init__(self, model: str = "", *, binary: str | None = None, turn_timeout_s: float = 90.0):
        self.model = "" if model in ("", "default") else model
        self.name = f"gemini-plan:{self.model or 'default'}"
        self.binary = binary
        self.turn_timeout_s = turn_timeout_s
        self.timing = StreamTiming()
        self._spare: cli.Spare | None = None
        self._refill: asyncio.Task | None = None

    def _spare_for(self) -> cli.Spare:
        if self._spare is None:
            b = self.binary or cli.find("gemini")
            if not b:
                raise ProviderError(
                    "The Gemini CLI (gemini) is not installed in a trusted folder, so the Gemini plan cannot be used."
                )
            self.binary = b
            self._spare = cli.shared_spare(argv(b, self.model), cli.child_env(b))
        return self._spare

    async def warm(self) -> None:
        await self._spare_for().refill()

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        self.timing = StreamTiming()
        spare = self._spare_for()
        run = await spare.take()
        self._refill = asyncio.create_task(spare.refill())
        sent_any = False
        try:
            assert run.proc.stdin and run.proc.stdout
            names = []
            for i, f in enumerate(images):
                n = f"screen-{i + 1}.jpg"
                fd = os.open(os.path.join(run.cwd, n), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as fh:
                    fh.write(f.jpeg)
                names.append(n)
            run.proc.stdin.write(stdin_text(messages, images, names).encode())
            await run.proc.stdin.drain()
            run.proc.stdin.close()
            self.timing.mark_headers()
            loop = asyncio.get_running_loop()
            deadline = loop.time() + self.turn_timeout_s
            while True:
                left = deadline - loop.time()
                if left <= 0:
                    raise ProviderError(f"Gemini did not answer within {int(self.turn_timeout_s)} s", status=504)
                async with asyncio.timeout(left):  # not wait_for (tests/test_no_wait_for.py)
                    raw = await run.proc.stdout.readline()
                if not raw:
                    break
                try:
                    event = json.loads(raw)
                except ValueError:
                    continue
                text = text_of(event)
                if text:
                    if not sent_any:
                        self.timing.mark_token()
                    sent_any = True
                    yield text
                elif event.get("type") == "result":
                    if event.get("status") not in (None, "success"):
                        err = event.get("error")
                        msg = str(err.get("message") if isinstance(err, dict) else err or event.get("status"))[:300]
                        raise ProviderError(f"Gemini plan: {msg}", status=cli.classify(msg))
                    break
                elif event.get("type") == "error":
                    msg = str(event.get("message") or event)[:300]
                    raise ProviderError(f"Gemini plan: {msg}", status=cli.classify(msg))
            if not sent_any:
                tail = await cli.finish(run)
                raise ProviderError(
                    f"Gemini plan gave no answer. {tail.strip()[-200:]}".strip(), status=cli.classify(tail)
                )
            self.timing.mark_done()
        except asyncio.TimeoutError as exc:
            raise ProviderError(f"Gemini did not answer within {int(self.turn_timeout_s)} s", status=504) from exc
        finally:
            await cli.finish(run)


def create(model: str, config: Any = None) -> GeminiPlanProvider:
    return GeminiPlanProvider(model)

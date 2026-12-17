"""AIRA Mini: plans with the user's own Claude plan through Claude Code (`claude -p`), with no API key.

Locked down like the ChatGPT plan: no tools at all (`--tools ""`), no MCP servers (`--strict-mcp-config`), no
settings, hooks or plugins from any folder (`--setting-sources ""`), no slash commands, nothing saved
(`--no-session-persistence`), one answer per process in an empty private folder. The screen frames travel as images
inside the one message (stream-json input), never as files. The text streams back as it is written, so the brain can
run the first command line while the model is still writing the next.

`claude-plan:<model>` uses Claude Code's default sign-in; `claude-plan:<model>@<config folder>` uses that folder
(CLAUDE_CONFIG_DIR), which is how AIRA Mini picks one of the accounts in AIRA Workspace.
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
from typing import Any, AsyncIterator, Sequence

from ..types import Frame, Message, ToolSpec
from . import _cliplan as cli
from .base import ProviderError, StreamTiming

SYSTEM = (
    "You are the planner inside AIRA Mini, which operates the user's Mac. The user message holds your full "
    "instructions, the conversation and the newest screen pictures. Answer with exactly what the instructions ask "
    "for (command lines), nothing else: no tools, no explanations outside the commands."
)
MODEL_RE = re.compile(r"^[A-Za-z0-9._\-\[\]]{1,80}$")


def argv(binary: str, model: str) -> list[str]:
    a = [
        binary,
        "-p",
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--verbose",
        "--include-partial-messages",
        "--tools",
        "",
        "--strict-mcp-config",
        "--setting-sources",
        "",
        "--disable-slash-commands",
        "--no-session-persistence",
        "--system-prompt",
        SYSTEM,
    ]
    if model and model != "default" and MODEL_RE.match(model):
        a += ["--model", model]
    return a


def user_message(messages: Sequence[Message], images: Sequence[Frame]) -> str:
    system, text = cli.prompt_text(messages)
    content: list[dict[str, Any]] = []
    for i, f in enumerate(images):
        content.append({"type": "text", "text": cli.frame_note(f, i, len(images))})
        content.append(
            {
                "type": "image",
                "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(f.jpeg).decode()},
            }
        )
    content.append({"type": "text", "text": f"INSTRUCTIONS\n{system}\n\nREQUEST\n{text}" if system else text})
    return json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n"


def text_of(event: dict) -> tuple[str, str]:
    """('delta', text) for streamed text, ('whole', text) for a finished message, ('', '') otherwise."""
    if event.get("type") == "stream_event":
        e = event.get("event") or {}
        d = e.get("delta") or {}
        if e.get("type") == "content_block_delta" and d.get("type") == "text_delta":
            return "delta", str(d.get("text") or "")
    if event.get("type") == "assistant":
        blocks = (event.get("message") or {}).get("content") or []
        return "whole", "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
    return "", ""


class ClaudePlanProvider:
    """One Claude plan account, through Claude Code."""

    supports_images = True
    supports_audio_in = False
    coordinate_space = "pixels"

    def __init__(self, model: str = "", *, home: str = "", binary: str | None = None, turn_timeout_s: float = 90.0):
        model, _, at_home = model.partition("@")
        self.model = "" if model in ("", "default") else model
        self.home = home or at_home
        self.name = f"claude-plan:{self.model or 'default'}"
        self.binary = binary
        self.turn_timeout_s = turn_timeout_s
        self.timing = StreamTiming()
        self._spare: cli.Spare | None = None
        self._refill: asyncio.Task | None = None

    def _spare_for(self) -> cli.Spare:
        if self._spare is None:
            b = self.binary or cli.find("claude")
            if not b:
                raise ProviderError(
                    "Claude Code (claude) is not installed in a trusted folder, so the Claude plan cannot be used."
                )
            self.binary = b
            extra = {"CLAUDE_CONFIG_DIR": self.home} if self.home else {}
            self._spare = cli.shared_spare(argv(b, self.model), cli.child_env(b, extra))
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
        refill = asyncio.create_task(spare.refill())  # the next step's process starts now
        sent_any = False
        try:
            assert run.proc.stdin and run.proc.stdout
            run.proc.stdin.write(user_message(messages, images).encode())
            await run.proc.stdin.drain()
            run.proc.stdin.close()
            self.timing.mark_headers()
            loop = asyncio.get_running_loop()
            deadline = loop.time() + self.turn_timeout_s
            whole = ""
            while True:
                left = deadline - loop.time()
                if left <= 0:
                    raise ProviderError(f"Claude did not answer within {int(self.turn_timeout_s)} s", status=504)
                async with asyncio.timeout(left):  # not wait_for (tests/test_no_wait_for.py)
                    raw = await run.proc.stdout.readline()
                if not raw:
                    break
                try:
                    event = json.loads(raw)
                except ValueError:
                    continue
                kind, text = text_of(event)
                if kind == "delta" and text:
                    if not sent_any:
                        self.timing.mark_token()
                    sent_any = True
                    yield text
                elif kind == "whole":
                    whole = text
                elif event.get("type") == "result":
                    if event.get("is_error") or event.get("subtype") not in (None, "success"):
                        msg = str(event.get("result") or event.get("subtype") or "error")[:300]
                        raise ProviderError(f"Claude plan: {msg}", status=cli.classify(msg))
                    if not sent_any and (whole or event.get("result")):
                        self.timing.mark_token()
                        sent_any = True
                        yield whole or str(event.get("result"))
                    break
            if not sent_any:
                tail = await cli.finish(run)
                raise ProviderError(
                    f"Claude plan gave no answer. {tail.strip()[-200:]}".strip(), status=cli.classify(tail)
                )
            self.timing.mark_done()
        except asyncio.TimeoutError as exc:
            raise ProviderError(f"Claude did not answer within {int(self.turn_timeout_s)} s", status=504) from exc
        finally:
            await cli.finish(run)
            self._refill = refill  # keeps the task referenced until it has started the next process


def create(model: str, config: Any = None) -> ClaudePlanProvider:
    return ClaudePlanProvider(model)

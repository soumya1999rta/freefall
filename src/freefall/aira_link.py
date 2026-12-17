"""AIRA Mini -> big AIRA: requests that are hers, not the screen's (owner 2026-12-17: "one AIRA").

"AIRA, remind me in two minutes to drink water" is not a screen task: big AIRA has the reminders, his chats, the
Planner, memory, the care tools and the rest. Such a request goes to her over a private socket in her own data folder
(~/Library/Application Support/AIRA/mini/aira.sock, mode 0600, with the token she writes next to it), and Mini says
her answer.

Safety:
* Only HIS words go: the text of a task he started himself (spoken or typed in Mini). Text from the screen, a web page
  or a model never reaches AIRA this way, and a task an MCP client started is never handed over.
* AIRA treats it like a request typed in her own window: her confirmations (send, pay, delete, ...) show on her screen.
* Which requests go is decided by plain rules on his words (no model, no delay); a request that starts like a screen
  action ("open ...", "click ...") always stays with Mini.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Any

LINK_DIR = Path.home() / "Library" / "Application Support" / "AIRA" / "mini"
SOCKET = LINK_DIR / "aira.sock"
TOKEN = LINK_DIR / "token"
ANSWER_S = 20 * 60  # AIRA may work for a while (a document, a search); she answers when done
AIRA_APP = Path("/Applications/AIRA.app")
OPEN_WAIT_S = 60  # AIRA opening in the background takes about 10-30 s on this Mac
MAX_TEXT = 2000

_SCREEN_FIRST = re.compile(
    r"^(?:open|close|quit|click|double|scroll|type|press|go to|go back|switch to|select|drag|move|zoom|search for|"
    r"search|find on|play|pause|show me|read (?:this|the screen)|what(?:'s| is) on (?:the |my )?screen)\b",
    re.IGNORECASE,
)
_POLITE = re.compile(
    r"^(?:please|can you|could you|would you|will you|kindly|i want you to|i'd like you to)[\s,]+", re.I
)
_HERS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"^(?:ask|tell) (?:big )?aira\b",
        r"\bremind me\b",
        r"\bset (?:a |an |my )?(?:reminder|alarm|timer)\b",
        r"\bwake me\b",
        r"\b(?:send|write) (?:a |an )?(?:message|whatsapp|text|telegram|email|mail)\b",
        r"^(?:message|text|whatsapp|telegram) \w+",
        r"\bwhat(?:'s| is) on my (?:calendar|schedule|planner|agenda)\b",
        r"\b(?:my )?(?:calendar|schedule|agenda|meetings?) (?:for |on )?(?:today|tomorrow|this week|next week)\b",
        r"\badd .+ to my (?:calendar|planner|list|to-?do|to do list|shopping list)\b",
        r"\bplan my day\b",
        r"\bremember (?:that|this|my|to)\b",
        r"\bdo you remember\b",
        r"\bwhat did i\b",
        r"\b(?:medicine|medicines|tablet|tablets|pills?)\b",
        r"\bhow much did i spend\b",
        r"\b(?:cash book|expenses?)\b",
        r"\bweather\b",
    )
]


def settings() -> dict:
    from .aira_handsfree import settings as mini_settings

    return mini_settings()


def is_hers(text: str) -> bool:
    """True when the request is for big AIRA (see the module doc). Plain rules on his own words."""
    t = _POLITE.sub("", text.strip()).strip()
    if not t or _SCREEN_FIRST.match(t):
        return False
    return any(p.search(t) for p in _HERS)


class NotRunning(RuntimeError):
    pass


async def ask(text: str, *, socket_path: Path = SOCKET, token_path: Path = TOKEN, timeout_s: float = ANSWER_S) -> str:
    """Send his request to AIRA and return her answer."""
    try:
        token = token_path.read_text().strip()
    except OSError:
        raise NotRunning("AIRA is not open on this Mac.") from None
    try:
        reader, writer = await asyncio.open_unix_connection(str(socket_path), limit=1 << 20)
    except OSError:
        raise NotRunning("AIRA is not open on this Mac.") from None
    try:
        writer.write((json.dumps({"token": token, "op": "ask", "text": text[:MAX_TEXT]}) + "\n").encode())
        await writer.drain()
        async with asyncio.timeout(timeout_s):
            line = await reader.readline()
        reply = json.loads(line or b"{}")
    finally:
        writer.close()
    if not isinstance(reply, dict) or not reply.get("ok"):
        raise RuntimeError(str((reply or {}).get("error") or "AIRA gave no answer.")[:300])
    return str(reply.get("text") or "Done.")


async def ping(*, socket_path: Path | None = None, token_path: Path | None = None) -> bool:
    """True when AIRA's door is open and answers (a socket left by a crash does not count)."""
    try:
        token = (token_path or TOKEN).read_text().strip()
        reader, writer = await asyncio.open_unix_connection(str(socket_path or SOCKET))
    except OSError:
        return False
    try:
        writer.write((json.dumps({"token": token, "op": "ping"}) + "\n").encode())
        await writer.drain()
        async with asyncio.timeout(3):
            reply = json.loads(await reader.readline() or b"{}")
        return isinstance(reply, dict) and reply.get("ok") is True
    except (OSError, ValueError, TimeoutError):
        return False
    finally:
        writer.close()


async def _launch(app: Path) -> bool:
    proc = await asyncio.create_subprocess_exec(
        "/usr/bin/open",
        "-g",
        "-a",
        str(app),
        "--args",
        "--background",
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    return await proc.wait() == 0


async def open_aira(
    *,
    app: Path | None = None,
    wait_s: float = OPEN_WAIT_S,
    poll_s: float = 0.5,
    is_open: Any = None,
    launch: Any = None,
) -> bool:
    """AIRA is closed: open her in the background (no window, nothing in front of him) and wait for her door."""
    app = app or AIRA_APP
    if settings().get("open_aira", True) is False or not app.exists():
        return False
    if not await (launch or _launch)(app):
        return False
    check = is_open or ping
    try:
        async with asyncio.timeout(wait_s):
            while not await check():
                await asyncio.sleep(poll_s)
    except TimeoutError:
        return False
    return True


def spoken(text: str, limit: int = 400) -> str:
    """Her answer as Mini says it: plain words, no markdown, not too long."""
    t = re.sub(r"[*_`#>]+", "", text)
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) <= limit:
        return t
    cut = t[:limit]
    end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
    return (cut[: end + 1] if end > 80 else cut.rstrip() + "…").strip()


def start(session: Any, text: str, mode: Any = None) -> dict:
    """Run a request he made as a task of its own that big AIRA answers (like an instant command)."""
    session.mode = mode or session.mode
    t = session.tasks.add(text, activate=True)
    session.user_tasks.add(t.id)
    session.stopped.discard(t.id)
    session.asked.discard(t.id)
    session.current = t.id
    session.job = asyncio.create_task(run(session, t, text))
    return session.describe(t)


async def run(session: Any, t: Any, text: str) -> None:
    try:
        await session.publish_tasks()
        await session.label("Asking AIRA")
        try:
            answer = await ask(text)
        except NotRunning:
            await session.label("Opening AIRA")
            if not await open_aira():
                raise
            await session.label("Asking AIRA")
            answer = await ask(text)
        session.tasks.note("AIRA: " + spoken(answer, 1000), t.id)
        await session.emit("say", text=spoken(answer))
    except asyncio.CancelledError:
        await session._cancelled_job(t)
        raise
    except Exception as exc:  # noqa: BLE001 - shown to him, never stops Mini
        session.stopped.add(t.id)
        message = str(exc) or type(exc).__name__
        session.tasks.note(message, t.id)
        print(f"aira link: {type(exc).__name__}", file=sys.stderr, flush=True)
        await session.emit("error", code="aira", message=message[:300])
    session.tasks.done(t.id)
    session.current = None
    await session.publish_tasks()
    await session.label("Listening")


def maybe_start(session: Any, text: str, mode: Any = None) -> dict | None:
    """The hook in Session.start: his own request that is AIRA's -> handed over; otherwise None."""
    if settings().get("hand_to_aira", True) is False or not is_hers(text):
        return None
    if (mode or session.mode) not in ("background", "drive"):
        return None  # Dry-run and Guide never act, so nothing goes to AIRA either
    return start(session, text, mode)

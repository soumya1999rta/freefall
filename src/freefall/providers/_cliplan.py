"""AIRA Mini: shared parts of the plan providers that run the user's own AI command-line apps (Claude Code, Gemini
CLI) for one answer at a time, the way `chatgpt.py` runs Codex.

* Only trusted executables (`chatgpt.trusted_executable`: owned by the user or root, not writable by others).
* A trimmed environment: no API keys, no proxies the user did not set, PATH with trusted folders only.
* An empty private working folder per answer, removed afterwards.
* One spare process is started ahead of time (`Spare`), so the CLI's start-up (about a second for a Node CLI) is not
  paid on the step that is waiting for it.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
from dataclasses import dataclass, field
from typing import Sequence

from ..types import Frame, Message
from .chatgpt import _SYSTEM_PATH, _candidate_dirs, _safe_owner, trusted_executable
from pathlib import Path

ENV_KEEP = {
    "HOME",
    "USER",
    "LOGNAME",
    "SHELL",
    "TMPDIR",
    "LANG",
    "TERM",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "HTTPS_PROXY",
    "HTTP_PROXY",
    "NO_PROXY",
    "ALL_PROXY",
    "https_proxy",
    "http_proxy",
    "no_proxy",
    "all_proxy",
    "__CF_USER_TEXT_ENCODING",
}

LIMIT_WORDS = (
    "usage limit",
    "rate limit",
    "limit reached",
    "quota",
    "resource_exhausted",
    "429",
    "too many requests",
    "credit balance",
    "out of credits",
)
SIGNED_OUT_WORDS = (
    "not logged in",
    "please run /login",
    "login",
    "sign in",
    "unauthorized",
    "401",
    "oauth",
    "authentication",
    "auth method",  # the Gemini CLI with no sign-in set up
)


def find(name: str, home: Path | None = None) -> str | None:
    """The first trusted `name` in the usual install folders."""
    for d in [*_candidate_dirs(home or Path.home()), "/opt/homebrew/bin", "/usr/local/bin", *_SYSTEM_PATH]:
        p = os.path.join(d, name)
        if os.path.isfile(p) and os.access(p, os.X_OK):
            ok = trusted_executable(p)
            if ok:
                return ok
    return None


def child_env(binary: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    out = {k: v for k, v in os.environ.items() if k in ENV_KEEP or k.startswith("LC_")}
    folders = [
        os.path.dirname(binary),
        os.path.dirname(os.path.realpath(binary)),
        *_candidate_dirs(Path.home()),
        "/opt/homebrew/bin",
        "/usr/local/bin",
        *_SYSTEM_PATH,
    ]
    path: list[str] = []
    for f in folders:
        if f not in path and os.path.isdir(f) and _safe_owner(Path(f)):
            path.append(f)
    out["PATH"] = os.pathsep.join(path)
    out.update(extra or {})
    return out


def prompt_text(messages: Sequence[Message]) -> tuple[str, str]:
    """(instructions, conversation) as plain text, the same layout as the ChatGPT plan."""
    system = "\n\n".join(m.content for m in messages if m.role == "system" and m.content)
    convo = [m for m in messages if m.role != "system" and m.content]
    if len(convo) == 1:
        text = convo[0].content
    else:
        text = "\n\n".join(f"[{m.role}]\n{m.content}" for m in convo)
    return system, text or "Look at the screen and choose the next commands."


def frame_note(f: Frame, i: int, n: int) -> str:
    parts = [f"Screen picture {i + 1} of {n}: {f.width}x{f.height} pixels"]
    if f.label:
        parts.append(f.label)
    return " · ".join(parts) + ". Coordinates are pixels of this picture."


def classify(text: str) -> int | None:
    """An HTTP-like status for an error text, so the brain and the account chain know what happened."""
    t = text.lower()
    if any(w in t for w in LIMIT_WORDS):
        return 429
    if any(w in t for w in SIGNED_OUT_WORDS):
        return 401
    return None


@dataclass
class Running:
    proc: asyncio.subprocess.Process
    cwd: str
    started: float = 0.0
    used: bool = False


@dataclass
class Spare:
    """At most one idle, already started process with the same command line."""

    argv: list[str]
    env: dict[str, str]
    max_idle_s: float = 600.0
    _ready: Running | None = field(default=None, init=False)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)

    async def _start(self) -> Running:
        cwd = tempfile.mkdtemp(prefix="aira-mini-")
        os.chmod(cwd, 0o700)
        proc = await asyncio.create_subprocess_exec(
            *self.argv,
            cwd=cwd,
            env=self.env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=16 * 1024 * 1024,
        )
        return Running(proc, cwd, asyncio.get_running_loop().time())

    async def take(self) -> Running:
        async with self._lock:
            r, self._ready = self._ready, None
        now = asyncio.get_running_loop().time()
        if r and r.proc.returncode is None and now - r.started < self.max_idle_s:
            return r
        if r:
            await finish(r)
        return await self._start()

    async def refill(self) -> None:
        async with self._lock:
            if self._ready is None:
                try:
                    self._ready = await self._start()
                except OSError:
                    self._ready = None

    async def close(self) -> None:
        async with self._lock:
            r, self._ready = self._ready, None
        if r:
            await finish(r)


async def finish(r: Running) -> str:
    """Stops the process if it still runs, removes its folder, returns the end of what it wrote on stderr."""
    tail = ""
    if r.proc.returncode is None:
        try:
            r.proc.kill()
        except ProcessLookupError:
            pass
    try:
        if r.proc.stderr is not None:
            async with asyncio.timeout(2):  # not wait_for (tests/test_no_wait_for.py)
                data = await r.proc.stderr.read()
            tail = data.decode(errors="replace")[-600:]
    except (asyncio.TimeoutError, ValueError):
        pass
    try:
        async with asyncio.timeout(5):
            await r.proc.wait()
    except asyncio.TimeoutError:
        pass
    shutil.rmtree(r.cwd, ignore_errors=True)
    return tail


# The brain makes a new provider object for every task: the spare processes live here, one per command line and
# account, like Codex's shared app-servers.
_SPARES: dict[tuple, Spare] = {}


def shared_spare(argv: list[str], env: dict[str, str]) -> Spare:
    key = (tuple(argv), env.get("CLAUDE_CONFIG_DIR", ""), env.get("CODEX_HOME", ""))
    sp = _SPARES.get(key)
    if sp is None:
        sp = _SPARES[key] = Spare(argv, env)
    return sp


async def close_all() -> None:
    for key, sp in list(_SPARES.items()):
        _SPARES.pop(key, None)
        await sp.close()

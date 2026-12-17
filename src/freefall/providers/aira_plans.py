"""AIRA Mini: the user's paid AI plans as ONE model (`aira:`), picked the way AIRA Workspace picks accounts.

Owner 2026-12-17: "it should use any [of my paid plans] … pick from the workspace". The accounts are the ones AIRA
Workspace already keeps (nothing is signed in or copied here):

* Claude: each account's config folder in AIRA's data (`workspace/claude-profiles/<id>/home`), only those AIRA's
  account keeper last found working (`workspace-company/claude-accounts.json`, state "works").
* ChatGPT: each Codex account's home (`workspace/codex-accounts/<id>/home`), through the existing `chatgpt` provider.
* Gemini: the Gemini CLI's own Google sign-in.

The order and models come from `~/.config/aira-mini/plans.json` when it exists, e.g.
``{"order": ["codex", "claude", "gemini"], "models": {"claude": "haiku", "gemini": "gemini-3-flash"}}``.
A plan that answers "limit reached" rests for 30 minutes, a signed-out one until AIRA Mini restarts; the step then
goes to the next plan at once. A plan that already started answering is never switched mid-answer.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Sequence

from ..types import Frame, Message, ToolSpec
from .base import ProviderError, StreamTiming

AIRA_DATA = Path.home() / "Library" / "Application Support" / "AIRA"
SETTINGS = Path.home() / ".config" / "aira-mini" / "plans.json"
REST_S = {429: 30 * 60, 401: 10**9}
# When each plan may be tried again (kept for the whole brain: a new provider object is made for every task).
_REST: dict[str, float] = {}
# Measured 2026-12-17 on his Mac, one picture question, warm CLI: Claude (haiku) 0.6-0.8 s, ChatGPT (Codex) 3.3 s to
# the first word. Gemini only when its CLI has a sign-in method.
DEFAULT_ORDER = ["claude", "codex", "gemini"]
DEFAULT_MODELS = {"claude": "haiku", "codex": "", "gemini": ""}


@dataclass
class Plan:
    kind: str  # claude | codex | gemini
    label: str
    home: str = ""
    model: str = ""
    provider: Any = None

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.home}"


def settings(path: Path | None = None) -> dict:
    try:
        d = json.loads((path or SETTINGS).read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def gemini_signed_in(home: Path | None = None) -> bool:
    """The Gemini CLI answers only with a sign-in method in ~/.gemini/settings.json or a Google variable set."""
    if any(os.environ.get(v) for v in ("GEMINI_API_KEY", "GOOGLE_GENAI_USE_VERTEXAI", "GOOGLE_GENAI_USE_GCA")):
        return True
    try:
        s = json.loads(((home or Path.home()) / ".gemini" / "settings.json").read_text())
    except (OSError, ValueError):
        return False
    auth = ((s.get("security") or {}).get("auth") or {}) if isinstance(s, dict) else {}
    return bool(auth.get("selectedType") or (isinstance(s, dict) and s.get("selectedAuthType")))


def discover(data: Path = AIRA_DATA, conf: dict | None = None, have: Callable[[str], bool] | None = None) -> list[Plan]:
    """The plans in the user's order. `have(name)` says whether a CLI is installed (replaced in tests)."""
    from . import _cliplan

    conf = settings() if conf is None else conf
    have = have or (lambda name: _cliplan.find(name) is not None and (name != "gemini" or gemini_signed_in()))
    order = [k for k in conf.get("order", DEFAULT_ORDER) if k in DEFAULT_ORDER] or DEFAULT_ORDER
    models = {**DEFAULT_MODELS, **{k: str(v) for k, v in (conf.get("models") or {}).items() if k in DEFAULT_MODELS}}
    plans: list[Plan] = []
    for kind in order:
        if kind == "claude" and have("claude"):
            try:
                states = json.loads((data / "workspace-company" / "claude-accounts.json").read_text())
            except (OSError, ValueError):
                states = {}
            homes = sorted(
                h
                for h, s in states.items()
                if h and isinstance(s, dict) and s.get("state") == "works" and Path(h).is_dir()
            )
            for i, h in enumerate(homes):
                plans.append(Plan("claude", f"Claude account {i + 1}", h, models["claude"]))
        elif kind == "codex" and have("codex"):
            root = data / "workspace" / "codex-accounts"
            homes = sorted(str(p / "home") for p in root.iterdir() if (p / "home").is_dir()) if root.is_dir() else []
            for i, h in enumerate(homes):
                plans.append(Plan("codex", f"ChatGPT account {i + 1}", h, models["codex"]))
        elif kind == "gemini" and have("gemini"):
            plans.append(Plan("gemini", "Gemini", "", models["gemini"]))
    return plans


def make(plan: Plan, config: Any) -> Any:
    if plan.kind == "claude":
        from .claude_plan import ClaudePlanProvider

        return ClaudePlanProvider(plan.model, home=plan.home)
    if plan.kind == "gemini":
        from .gemini_plan import GeminiPlanProvider

        return GeminiPlanProvider(plan.model)
    from . import chatgpt

    base = chatgpt.create(plan.model, config)
    if base.codex_bin and plan.home:
        codex = base.codex_bin
        # Its own app-server per account: the env prefix makes the command line (the server's key) differ.
        base._argv = ["/usr/bin/env", f"CODEX_HOME={plan.home}", *chatgpt.launch_argv(codex)]
        env = {**chatgpt.child_env(codex), "CODEX_HOME": plan.home}
        base._factory = lambda argv, cwd: chatgpt.ProcessTransport(argv, cwd, env)
    return base


@dataclass
class AiraPlansProvider:
    plans: list[Plan]
    config: Any = None
    now: Callable[[], float] = time.monotonic
    name: str = "aira:plans"
    supports_images: bool = True
    supports_audio_in: bool = False
    coordinate_space: str = "pixels"
    timing: StreamTiming = field(default_factory=StreamTiming)
    last_used: str = ""

    def _ready(self) -> list[Plan]:
        t = self.now()
        return [p for p in self.plans if _REST.get(p.key, 0.0) <= t]

    def _provider(self, p: Plan) -> Any:
        if p.provider is None:
            p.provider = make(p, self.config)
        return p.provider

    async def warm(self) -> None:
        for p in self._ready()[:1]:
            w = getattr(self._provider(p), "warm", None)
            if w:
                try:
                    await w()
                except Exception:  # noqa: BLE001 - the first request reports it
                    pass

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        ready = self._ready()
        if not ready:
            raise ProviderError(
                "All of your AI plans are resting after a limit or a sign-out. AIRA Mini tries them again in a while.",
                status=429,
            )
        errors: list[str] = []
        for p in ready:
            prov = self._provider(p)
            started = False
            try:
                async for text in prov.stream(messages, images=images, tools=tools, max_tokens=max_tokens):
                    if not started:
                        started = True
                        self.last_used = p.label
                    yield text
                self.timing = getattr(prov, "timing", self.timing)
                return
            except ProviderError as exc:
                self.timing = getattr(prov, "timing", self.timing)
                status = getattr(exc, "status", None)
                if started or status not in REST_S:
                    raise
                _REST[p.key] = self.now() + REST_S[status]
                errors.append(f"{p.label}: {'limit reached' if status == 429 else 'signed out'}")
        raise ProviderError("No plan could answer: " + "; ".join(errors), status=429)


def create(model: str, config: Any = None) -> AiraPlansProvider:
    """`aira:` = every plan in the user's order; `aira:claude`, `aira:codex` or `aira:gemini` = only that kind."""
    plans = discover()
    kind = (model or "").strip().lower()
    if kind in DEFAULT_ORDER:
        plans = [p for p in plans if p.kind == kind]
    if not plans:
        raise ProviderError("AIRA Mini found none of your AI plans (Claude, ChatGPT or Gemini) in AIRA Workspace.")
    return AiraPlansProvider(plans, config)

"""AIRA Mini: the user's own plans as models (claude_plan, gemini_plan, aira_plans), with fake CLIs: no plan is used."""

import asyncio
import json
import os
import stat
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from freefall.providers import _cliplan, aira_plans, get_provider  # noqa: E402
from freefall.providers.base import ProviderError  # noqa: E402
from freefall.providers.claude_plan import ClaudePlanProvider, argv as claude_argv  # noqa: E402
from freefall.providers.gemini_plan import GeminiPlanProvider  # noqa: E402
from freefall.types import Frame, Message  # noqa: E402

FRAME = Frame(jpeg=b"\xff\xd8fake-jpeg\xff\xd9", width=1280, height=800, t=1.0, label="screen 1 of 1 (cursor here)")
MSGS = [Message("system", "Write one command per line."), Message("user", "open Safari")]


def fake(tmp: Path, name: str, body: str) -> str:
    p = tmp / name
    p.write_text(f"#!{sys.executable}\nimport json, os, sys\n{body}\n")
    p.chmod(stat.S_IRWXU)
    return str(p)


async def collect(prov, images=(FRAME,)):
    return "".join([t async for t in prov.stream(MSGS, images=images)])


def run(coro):
    """Runs a test coroutine, then stops the spare processes on the same loop."""

    async def wrapped():
        try:
            return await coro
        finally:
            await asyncio.sleep(0.05)
            await _cliplan.close_all()

    return asyncio.run(wrapped())


@pytest.fixture(autouse=True)
def fresh():
    yield
    # Spare processes belong to a loop that has ended: stop them directly.
    for sp in list(_cliplan._SPARES.values()):
        if sp._ready and sp._ready.proc.returncode is None:
            sp._ready.proc.kill()
    _cliplan._SPARES.clear()
    aira_plans._REST.clear()


def test_claude_is_locked_down_and_streams_text(tmp_path):
    seen = tmp_path / "seen.json"
    cli = fake(
        tmp_path,
        "claude",
        f"""
msg = json.loads(sys.stdin.readline())
json.dump({{"argv": sys.argv[1:], "msg": msg, "home": os.environ.get("CLAUDE_CONFIG_DIR"), "keys": [k for k in os.environ if "KEY" in k]}}, open({str(seen)!r}, "w"))
for t in ["open \\"Sa", "fari\\"\\n", "done \\"opened\\""]:
    print(json.dumps({{"type": "stream_event", "event": {{"type": "content_block_delta", "delta": {{"type": "text_delta", "text": t}}}}}}), flush=True)
print(json.dumps({{"type": "result", "subtype": "success", "is_error": False, "result": "x"}}), flush=True)
""",
    )
    os.environ["OPENAI_API_KEY"] = "must-not-leak"
    try:
        prov = ClaudePlanProvider("haiku", home=str(tmp_path / "acct"), binary=cli)
        out = run(collect(prov))
    finally:
        del os.environ["OPENAI_API_KEY"]
    assert out == 'open "Safari"\ndone "opened"'
    s = json.loads(seen.read_text())
    a = s["argv"]
    for flag in [
        "--tools",
        "--strict-mcp-config",
        "--setting-sources",
        "--disable-slash-commands",
        "--no-session-persistence",
    ]:
        assert flag in a
    assert a[a.index("--tools") + 1] == "" and a[a.index("--setting-sources") + 1] == ""
    assert a[a.index("--model") + 1] == "haiku"
    assert s["home"] == str(tmp_path / "acct")
    assert s["keys"] == []
    content = s["msg"]["message"]["content"]
    assert [c["type"] for c in content] == ["text", "image", "text"]
    assert content[1]["source"]["media_type"] == "image/jpeg"
    assert "INSTRUCTIONS\nWrite one command per line." in content[2]["text"] and "open Safari" in content[2]["text"]


def test_claude_limit_and_sign_out_are_told_apart(tmp_path):
    for text, status in [
        ("Claude AI usage limit reached|1766000000", 429),
        ("Invalid API key · Please run /login", 401),
    ]:
        cli = fake(
            tmp_path,
            f"claude{status}",
            f"""
sys.stdin.readline()
print(json.dumps({{"type": "result", "subtype": "success", "is_error": True, "result": {text!r}}}), flush=True)
""",
        )
        with pytest.raises(ProviderError) as e:
            run(collect(ClaudePlanProvider("", binary=cli)))
        assert e.value.status == status


def test_unsafe_model_names_are_ignored():
    a = claude_argv("/bin/claude", "haiku; rm -rf /")
    assert "--model" not in a


def test_gemini_reads_the_screen_from_a_private_file_and_streams(tmp_path):
    seen = tmp_path / "seen.json"
    cli = fake(
        tmp_path,
        "gemini",
        f"""
text = sys.stdin.read()
pics = [n for n in os.listdir(".") if n.endswith(".jpg")]
json.dump({{"argv": sys.argv[1:], "text": text, "pics": pics, "mode": oct(os.stat(pics[0]).st_mode & 0o777) if pics else ""}}, open({str(seen)!r}, "w"))
print(json.dumps({{"type": "init"}}), flush=True)
for t in ["press cmd+space\\n", "type \\"Safari\\""]:
    print(json.dumps({{"type": "message", "role": "assistant", "content": t, "delta": True}}), flush=True)
print(json.dumps({{"type": "result", "status": "success"}}), flush=True)
""",
    )
    out = run(collect(GeminiPlanProvider("gemini-3-flash", binary=cli)))
    assert out == 'press cmd+space\ntype "Safari"'
    s = json.loads(seen.read_text())
    assert s["argv"][:5] == ["-p", "", "--approval-mode", "plan", "-o"] and s["argv"][-2:] == ["-m", "gemini-3-flash"]
    assert s["pics"] == ["screen-1.jpg"] and s["mode"] == "0o600"
    assert "@screen-1.jpg" in s["text"] and "Do not use any tool" in s["text"]


def test_a_spare_process_is_ready_for_the_next_step(tmp_path):
    starts = tmp_path / "starts"
    cli = fake(
        tmp_path,
        "claude",
        f"""
open({str(starts)!r}, "a").write("x")
sys.stdin.readline()
print(json.dumps({{"type": "assistant", "message": {{"content": [{{"type": "text", "text": "done \\"ok\\""}}]}}}}), flush=True)
print(json.dumps({{"type": "result", "subtype": "success", "is_error": False, "result": "done"}}), flush=True)
""",
    )

    async def two():
        p1 = ClaudePlanProvider("", binary=cli)
        assert await collect(p1) == 'done "ok"'
        for _ in range(100):
            if len(starts.read_text()) >= 2:
                break
            await asyncio.sleep(0.05)
        p2 = ClaudePlanProvider("", binary=cli)  # the brain makes a new object per task
        assert await collect(p2) == 'done "ok"'
        for _ in range(100):  # the next spare starts in the background
            if len(starts.read_text()) >= 3:
                break
            await asyncio.sleep(0.05)

    run(two())
    # 1st step started one, then a spare; the 2nd step used the spare and started the next spare.
    assert starts.read_text() == "xxx"


class FakePlan:
    def __init__(self, label, outcome):
        self.label, self.outcome, self.calls = label, outcome, 0

    async def stream(self, messages, *, images=(), tools=(), max_tokens=800):
        self.calls += 1
        if isinstance(self.outcome, tuple):
            text, exc = self.outcome
            yield text
            raise exc
        if isinstance(self.outcome, Exception):
            raise self.outcome
        yield self.outcome


def chain(*outcomes):
    t = [1000.0]
    plans = []
    for i, o in enumerate(outcomes):
        p = aira_plans.Plan("claude", f"plan {i + 1}", f"/h{i}")
        p.provider = FakePlan(p.label, o)
        plans.append(p)
    return aira_plans.AiraPlansProvider(plans, now=lambda: t[0]), plans, t


def test_a_used_up_plan_rests_and_the_next_one_answers_at_once():
    prov, plans, t = chain(ProviderError("limit reached", status=429), 'done "ok"')
    assert run(collect(prov, ())) == 'done "ok"'
    assert prov.last_used == "plan 2"
    # The resting plan is skipped for 30 minutes (also by a new provider object), then tried again.
    prov2 = aira_plans.AiraPlansProvider(plans, now=lambda: t[0])
    assert run(collect(prov2, ())) == 'done "ok"' and plans[0].provider.calls == 1
    t[0] += 31 * 60
    run(collect(prov2, ()))
    assert plans[0].provider.calls == 2


def test_other_errors_and_half_answers_are_not_switched():
    prov, plans, _ = chain(ProviderError("bad request", status=400), "x")
    with pytest.raises(ProviderError, match="bad request"):
        run(collect(prov, ()))
    prov, plans, _ = chain(("click 1 2\n", ProviderError("limit", status=429)), "x")
    with pytest.raises(ProviderError):
        run(collect(prov, ()))
    assert plans[1].provider.calls == 0
    prov, plans, _ = chain(ProviderError("a", status=401), ProviderError("b", status=429))
    with pytest.raises(ProviderError, match="No plan could answer: plan 1: signed out; plan 2: limit reached"):
        run(collect(prov, ()))


def test_the_plans_come_from_aira_workspace_in_his_order(tmp_path):
    data = tmp_path / "AIRA"
    good, blocked = (
        data / "workspace" / "claude-profiles" / "a" / "home",
        data / "workspace" / "claude-profiles" / "b" / "home",
    )
    for h in (good, blocked, data / "workspace" / "codex-accounts" / "c1" / "home"):
        h.mkdir(parents=True)
    (data / "workspace-company").mkdir()
    (data / "workspace-company" / "claude-accounts.json").write_text(
        json.dumps({"": {"state": "works"}, str(good): {"state": "works"}, str(blocked): {"state": "blocked"}})
    )
    plans = aira_plans.discover(
        data, {"order": ["claude", "gemini", "codex"], "models": {"claude": "sonnet"}}, have=lambda n: True
    )
    assert [(p.kind, p.home, p.model) for p in plans] == [
        ("claude", str(good), "sonnet"),
        ("gemini", "", ""),
        ("codex", str(data / "workspace" / "codex-accounts" / "c1" / "home"), ""),
    ]
    assert [p.kind for p in aira_plans.discover(data, {}, have=lambda n: n != "gemini")] == ["claude", "codex"]


def test_gemini_counts_only_with_a_sign_in_method(tmp_path, monkeypatch):
    for v in ("GEMINI_API_KEY", "GOOGLE_GENAI_USE_VERTEXAI", "GOOGLE_GENAI_USE_GCA"):
        monkeypatch.delenv(v, raising=False)
    assert not aira_plans.gemini_signed_in(tmp_path)
    (tmp_path / ".gemini").mkdir()
    (tmp_path / ".gemini" / "settings.json").write_text(json.dumps({"hooks": {}}))
    assert not aira_plans.gemini_signed_in(tmp_path)
    (tmp_path / ".gemini" / "settings.json").write_text(
        json.dumps({"security": {"auth": {"selectedType": "oauth-personal"}}})
    )
    assert aira_plans.gemini_signed_in(tmp_path)
    assert _cliplan.classify("Please set an Auth method in your settings.json") == 401


def test_the_names_are_registered_without_a_key():
    assert type(get_provider("claude-plan:")).__name__ == "ClaudePlanProvider"
    assert type(get_provider("gemini-plan:")).__name__ == "GeminiPlanProvider"


def test_the_plans_need_no_api_key():
    from freefall.cli import _key_vendor

    for spec in ["aira:default", "aira:claude", "claude-plan:haiku", "gemini-plan:"]:
        assert _key_vendor(spec) is None, spec

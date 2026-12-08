"""ORW-1328: the moment-prompt request says when the narrator holds none of the reading-owned tools, so the engine drops their calling guidance."""
import asyncio
from pathlib import Path

from src import orwell_engine


def _sent(monkeypatch, **kw):
    seen = {}

    async def fake_call(name, args, **_):
        seen.update(args)
        return {"systemPrompt": "x"}

    monkeypatch.setattr(orwell_engine, "_call", fake_call)
    asyncio.run(orwell_engine.get_moment_prompt("social", user="u", **kw))
    return seen


def test_the_flag_is_sent_only_when_asked(monkeypatch):
    assert _sent(monkeypatch, world_first=True, prose_toolless=True)["proseToolless"] is True
    assert "proseToolless" not in _sent(monkeypatch, world_first=True)


def test_the_turn_framing_passes_it_under_the_same_gate_as_the_tool_set():
    src = (Path(__file__).resolve().parents[1] / "routes" / "chat_helpers.py").read_text(encoding="utf-8")
    assert '{"prose_toolless": True} if _toolless_on() else {}' in src
    assert "_toolless_on = lambda: _toolless_set() and _was_read(user)" in src  # ORW-1553: per turn

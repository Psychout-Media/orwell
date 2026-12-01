"""ORW-1336 / ORW-1335: the player's own line (and the story's previous reply) ride the getMomentPrompt request, so the engine can say who
the line is aimed at and who it asks about. Cleared on a turn with no player line. Roles only."""
import asyncio
import importlib

oe = importlib.import_module("src.orwell_engine")


def _capture(monkeypatch):
    seen = []

    async def fake_call(name, args=None, user=None, timeout=None, *, quiet=False):
        seen.append((name, dict(args or {})))
        return {}

    monkeypatch.setattr(oe, "_call", fake_call)
    return seen


def test_the_player_line_rides_the_moment_prompt_and_clears(monkeypatch):
    seen = _capture(monkeypatch)
    oe.set_player_line("u1", "a question for one houseguest?", "the story's last reply")
    asyncio.run(oe.get_moment_prompt(user="u1"))
    assert seen[-1][0] == "getMomentPrompt"
    assert seen[-1][1]["playerLine"] == "a question for one houseguest?"
    assert seen[-1][1]["previousReply"] == "the story's last reply"
    asyncio.run(oe.get_moment_prompt(user="u2"))
    assert "playerLine" not in seen[-1][1]  # per user
    oe.set_player_line("u1", None)
    asyncio.run(oe.get_moment_prompt(user="u1"))
    assert "playerLine" not in seen[-1][1] and "previousReply" not in seen[-1][1]


def test_long_inputs_are_capped(monkeypatch):
    seen = _capture(monkeypatch)
    oe.set_player_line("u3", "x" * 9000, "y" * 9000)
    asyncio.run(oe.get_moment_prompt(user="u3"))
    assert len(seen[-1][1]["playerLine"]) == 4000 and len(seen[-1][1]["previousReply"]) == 4000
    oe.set_player_line("u3", None)

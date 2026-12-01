"""ORW-1219 (d): a live-season narrator prompt carries no assistant date/time block (zero real clocks, ORW-377); casting keeps it."""
import importlib

agent_loop = importlib.import_module("src.agent_loop")


def _system_text(game_mode) -> str:
    messages, _ = agent_loop._build_system_prompt(
        [{"role": "system", "content": "You are Big Brother: the host."}, {"role": "user", "content": "hi"}],
        model="m", active_document=None, mcp_mgr=None, disabled_tools=set(), game_mode=game_mode,
    )
    return "\n\n".join(m["content"] for m in messages if m.get("role") == "system")


def test_game_prompt_has_no_date_block_or_calendar_tools():
    for mode in (True, "game"):
        text = _system_text(mode)
        assert "## Current date and time" not in text
        assert "manage_calendar" not in text


def test_assistant_turn_keeps_the_date_block():
    assert "## Current date and time" in _system_text(False)

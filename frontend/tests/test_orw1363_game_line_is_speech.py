"""ORW-1363 (class ORW-1359, rows 15 and 16): in a game turn the player's line is speech to the house.

A line such as "don't use tools like that on me" must not switch off the game's tools, and a line that opens
"remember" / "note" / "save" must not be swallowed as a memory command. Ordinary chat keeps both rules.
Roles only; the lines are invented.
"""
import importlib
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src import tool_policy
from src.tool_policy import build_effective_tool_policy

chat_routes = importlib.import_module("routes.chat_routes")
_OWNER = "orw1363-player"
_TOOL_BAN_LINES = [
    "Don't use tools like that on me, Dana.",
    "Do not use any tools to win this, I say.",
    "no tools mode for the challenge, please",
]


# -- row 15: the policy seam (every route builds its tool policy here) ------------------------------------------

@pytest.mark.parametrize("line", _TOOL_BAN_LINES)
def test_a_non_game_line_still_goes_guide_only(line):
    pol = build_effective_tool_policy(last_user_message=line)
    assert pol.block_all_tool_calls and pol.mode == "guide_only"
    assert pol.blocks("getGameState")


@pytest.mark.parametrize("line", _TOOL_BAN_LINES)
def test_a_game_line_keeps_every_tool(line):
    pol = build_effective_tool_policy(last_user_message=line, game_turn=True)
    assert not pol.block_all_tool_calls and pol.mode != "guide_only"
    assert not pol.blocks("getGameState") and not pol.blocks("submitDecision")
    assert not pol.disabled_tools and not pol.hidden_tools


def test_a_game_turn_still_honours_the_denylist_it_was_given():
    pol = build_effective_tool_policy(disabled_tools={"bash"}, last_user_message=_TOOL_BAN_LINES[0], game_turn=True)
    assert pol.blocks("bash") and not pol.blocks("getGameState")


def test_detection_itself_is_unchanged_for_ordinary_chat():
    assert tool_policy.detect_guide_only_turn(_TOOL_BAN_LINES[0])
    assert tool_policy.detect_guide_only_turn("what is the weather") is None


# -- row 15 through the stream route: the policy call passes the turn's framing ----------------------------------

def test_the_stream_route_tells_the_policy_whether_the_turn_is_a_game_turn():
    import inspect
    src = inspect.getsource(chat_routes)
    i = src.index("tool_policy = build_effective_tool_policy(\n            disabled_tools=disabled_tools")
    assert "game_turn=bool(ctx.framed)" in src[i:i + 400]
    j = src.index("pre_context_tool_policy = build_effective_tool_policy(")
    assert "game_turn=_game_build_on()" in src[j:j + 300]


# -- row 16 through the plain API route -------------------------------------------------------------------------

class _Handler:
    def __init__(self):
        self.memory_calls = 0

    async def handle_memory_command(self, sess, message):
        self.memory_calls += 1
        return "Saved to memory: x" if message.lower().startswith(("remember", "note")) else None


@pytest.fixture
def api(monkeypatch):
    from core.session_manager import SessionManager
    handler = _Handler()
    app = FastAPI()

    @app.middleware("http")
    async def _signed_in(request, call_next):
        request.state.current_user = _OWNER
        return await call_next(request)

    app.include_router(chat_routes.setup_chat_routes(SessionManager(), handler, None, None, None, None))
    sid = f"orw1363-{uuid.uuid4().hex[:10]}"
    SessionManager().create_session(sid, "Season 1", "http://x", "the-model", owner=_OWNER)

    monkeypatch.setattr(chat_routes, "_clear_orphaned_session_endpoint", lambda *a, **k: False)
    monkeypatch.setattr(chat_routes, "_enforce_chat_privileges", lambda *a, **k: None)

    def set_state(state):
        from src import orwell_engine

        async def _gs(user=None):
            return state
        monkeypatch.setattr(orwell_engine, "get_game_state", _gs)

    return TestClient(app), handler, sid, set_state


def test_a_remember_line_in_a_game_session_is_not_swallowed_as_a_memory_command(api):
    client, handler, sid, set_state = api
    set_state({"started": True})
    res = client.post("/api/chat", json={"message": "Remember that night by the pool?", "session": sid})
    assert handler.memory_calls == 0
    assert res.status_code == 409, res.text
    assert "Saved to memory" not in res.text


def test_a_remember_line_in_ordinary_chat_is_still_a_memory_command(api):
    client, handler, sid, set_state = api
    set_state({"started": False})
    res = client.post("/api/chat", json={"message": "Remember that night by the pool?", "session": sid})
    assert handler.memory_calls == 1
    assert res.status_code == 200 and res.json()["response"].startswith("Saved to memory")

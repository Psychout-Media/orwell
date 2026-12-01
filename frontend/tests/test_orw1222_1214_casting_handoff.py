"""ORW-1222 / ORW-1214: the handoff from the casting interview to the game.

ORW-1222: a turn that reaches its run while the house-entry hold is up (the season committed, the cast still being written) waits,
with a "house still being written" stage line, and runs only when the hold clears; it never runs as a game turn on a half-written
house. ORW-1214: a gender the player stated in casting survives the first game turn (the ORW-476 heal reads the whole season's
player words, not the narrator's window, which a started game cuts at the season start). Roles only; no player text from prod."""
from __future__ import annotations

import asyncio
import importlib
import json

import pytest

importlib.import_module("src.agent_tools")
chat_routes = importlib.import_module("routes.chat_routes")
agent_loop = importlib.import_module("src.agent_loop")
authoring = importlib.import_module("src.orwell_cast_authoring")
oe = importlib.import_module("src.orwell_engine")
from core.models import ChatMessage, Session  # noqa: E402

U = "u-orw1222"


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    authoring.clear_house_entry_gate_block(U)
    monkeypatch.setattr(chat_routes, "_HOUSE_HOLD_POLL_S", 0.01, raising=False)
    monkeypatch.setattr(chat_routes, "_HOUSE_HOLD_NOTE_S", 0.0, raising=False)
    yield
    authoring.clear_house_entry_gate_block(U)


def _factory(calls):
    async def _prepare(request):
        calls.append(("prepare", authoring.house_entry_gate_status(U)))

        async def _stream():
            yield "data: narration\n\n"
            yield "data: [DONE]\n\n"
        return chat_routes._PreparedChatTurn(_stream, "s1", None, False)
    return chat_routes.make_ws_turn_stream_factory(_prepare)


def _stage(chunk):
    if not chunk.startswith("data: {"):
        return None
    d = json.loads(chunk[len("data: "):])
    return d if d.get("type") == "stage" else None


# ── ORW-1222 ──────────────────────────────────────────────────────────────────────────────────────────────

def test_a_turn_during_the_house_hold_waits_and_runs_only_after_it_clears():
    calls = []
    authoring.begin_house_entry_hold(U, {"authored": 2, "total": 15})
    gen = _factory(calls)({"message": "hi", "clientMsgId": "c1"}, "s1", U)

    async def go():
        out = [await gen.__anext__()]
        # the house is half-written: the pipeline (which would frame and play a game turn) has not run
        for _ in range(5):
            await asyncio.sleep(0.02)
        assert calls == []

        async def _release():
            await asyncio.sleep(0.05)
            authoring.clear_house_entry_gate_block(U)
        rel = asyncio.ensure_future(_release())
        async for c in gen:
            out.append(c)
        await rel
        return out
    out = _run(go())
    first = _stage(out[0])
    assert first and first["job"] == "turn" and first["stage"] == "house" and first["state"] == "running"
    assert first["n"] == 2 and first["of"] == 15 and "still being written" in first["label"]
    assert calls == [("prepare", None)]  # ran once, after the hold cleared
    done_i = next(i for i, c in enumerate(out) if (_stage(c) or {}).get("state") == "done")
    assert out.index("data: narration\n\n") > done_i
    assert out[-1] == "data: [DONE]\n\n"


def test_a_hold_that_outlasts_the_wait_ends_the_turn_unplayed(monkeypatch):
    monkeypatch.setattr(chat_routes, "_HOUSE_HOLD_MAX_S", 0.05, raising=False)
    calls = []
    authoring.begin_house_entry_hold(U, {"authored": 0, "total": 15})

    async def go():
        return [c async for c in _factory(calls)({"message": "hi"}, "s1", U)]
    out = _run(go())
    assert calls == []
    assert any(c.startswith("event: error") and "house-holding" in c for c in out)
    assert out[-1] == "data: [DONE]\n\n"


def test_no_hold_runs_the_turn_at_once_unchanged():
    calls = []

    async def go():
        return [c async for c in _factory(calls)({"message": "hi"}, "s1", U)]
    out = _run(go())
    assert calls == [("prepare", None)]
    assert out == ["data: narration\n\n", "data: [DONE]\n\n"]


# ── ORW-1214 ──────────────────────────────────────────────────────────────────────────────────────────────

def _season_session():
    """A season whose casting interview states a gender, then the first game message (no gender word)."""
    h = [ChatMessage(role="user", content="I'm Sam", metadata={"phase": "casting"}),
         ChatMessage(role="assistant", content="And how should the house refer to you?", metadata={"phase": "casting"}),
         ChatMessage(role="user", content="I am a man", metadata={"phase": "casting"}),
         ChatMessage(role="assistant", content="Got it.", metadata={"phase": "casting"}),
         ChatMessage(role="user", content="let's go", metadata={"phase": "game"})]
    return Session(id="s1", name="g", endpoint_url="", model="m", history=h)


def _engine(monkeypatch, gender="man"):
    sent = []

    async def _state(user=None, timeout=None):
        return {"started": True, "player": {"genderPresentation": gender}}

    async def _uc(fields=None, user=None):
        sent.append(dict(fields))
        return {}
    monkeypatch.setattr(oe, "get_game_state", _state)
    monkeypatch.setattr(oe, "update_casting", _uc)
    return sent


def test_the_season_words_include_the_casting_answer_the_narrator_window_drops():
    sess = _season_session()
    window = agent_loop._player_own_words(sess.get_context_messages(exclude_phases={"casting"}, exclude_pre_game=True, current_season_only=True))
    assert "man" not in window.split()  # the narrator's window: one game message
    assert "I am a man" in chat_routes.season_player_words(sess, True)
    assert chat_routes.season_player_words(sess, False) is None


def test_a_gender_stated_in_casting_survives_the_first_game_turn(monkeypatch):
    sent = _engine(monkeypatch)
    sess = _season_session()
    window = sess.get_context_messages(exclude_phases={"casting"}, exclude_pre_game=True, current_season_only=True)
    seen = {}

    async def fake_impl(*a, **kw):
        seen["kw"] = set(kw)
        yield "data: x\n\n"
    monkeypatch.setattr(agent_loop, "_stream_agent_loop_impl", fake_impl)
    agent_loop._GENDER_HEAL_DONE.discard(agent_loop._belt_key(U))

    async def go():
        return [e async for e in agent_loop.stream_agent_loop(
            "u", "m", window, owner=U,
            season_player_words=agent_loop._player_own_words(sess.get_context_messages(current_season_only=True)))]
    _run(go())
    assert sent == []  # the saved gender was not cleared
    assert "season_player_words" not in seen["kw"]  # consumed by the wrapper, never forwarded to the loop


def test_the_heal_never_clears_from_the_narrator_window_alone(monkeypatch):
    sent = _engine(monkeypatch)
    agent_loop._GENDER_HEAL_DONE.discard(agent_loop._belt_key(U))
    assert _run(agent_loop._heal_unstated_player_gender(U, "let's go", whole_season=False)) is False
    assert sent == []


def test_the_heal_still_clears_an_unstated_guess_across_the_whole_season(monkeypatch):
    sent = _engine(monkeypatch, gender="woman")
    agent_loop._GENDER_HEAL_DONE.discard(agent_loop._belt_key(U))
    assert _run(agent_loop._heal_unstated_player_gender(U, "I'm Sam\nlet's go", whole_season=True)) is True
    assert sent == [{"genderPresentation": "unset"}]


def test_a_gender_stated_at_the_start_of_a_long_season_is_still_in_the_season_words(monkeypatch):
    """ORW-1214 follow-up: the casting answer is the FIRST player row; over 20,000 characters of later play must not push it out
    (the heal re-arms on every restart, so a tail-only read would clear the saved gender on the next turn after one)."""
    sess = _season_session()
    sess.history.extend(ChatMessage(role="user", content="I walk to the kitchen and wait. " * 40, metadata={"phase": "game"})
                        for _ in range(40))
    words = chat_routes.season_player_words(sess, True)
    assert len(words) > 20000 and "I am a man" in words
    sent = _engine(monkeypatch)
    agent_loop._GENDER_HEAL_DONE.discard(agent_loop._belt_key(U))
    assert _run(agent_loop._heal_unstated_player_gender(U, words)) is False
    assert sent == []
    agent_loop._GENDER_HEAL_DONE.discard(agent_loop._belt_key(U))

"""ORW-1293 (TC-3.5): a question the reading proposes goes to the engine's `disposeAsk` before the settle, and the phrase-read paths stand down for that message."""
import asyncio

from src import orwell_engine
from src import reading_call as rc
from src import reading_dispose as rd

ROSTER = {"npc:1": "Role One", "npc:2": "Role Two", "npc:3": "Role Three"}
ROOMS = ["kitchen", "living-room"]
ASK = {"kind": "ask", "targets": {"ids": ["npc:1"], "room": None}, "words": "where did they go?", "pressed": [], "about": {"topic": "whereabouts", "subject": "npc:2"}}


def _raw(proposals):
    return [{"name": rc.TOOL_NAME, "arguments": {"proposals": proposals}}]


class _Engine:
    def __init__(self, outcome="answered"):
        self.calls, self.outcome = [], outcome

    async def dispose_ask(self, npc_id, topic, subject, user=None, expected_beat_seq=None, idempotency_key=None):
        self.calls.append(("ask", npc_id, topic, subject, idempotency_key))
        return {"outcome": self.outcome}

    async def get_game_state(self, user=None):
        return {"started": True, "house": [{"id": i, "name": n, "status": "active"} for i, n in ROSTER.items()]}

    async def whereabouts(self, user=None):
        return {"room": "kitchen"}

    async def game_status(self, user=None):
        return {}

    async def resolve_player_move(self, text, key=None, user=None, skip=None, **kw):
        self.calls.append(("resolve", tuple(skip or ())))
        return {}


def test_the_reading_keeps_a_typed_question_and_drops_a_bad_or_guessed_one():
    def one(**over):
        p = {"kind": "ask", "targets": {"ids": ["npc:1"]}, "words": "w", "sure": True, "about": {"topic": "secret", "subject": "npc:2"}}
        p.update(over)
        return rc.validate(_raw([p]), roster=ROSTER, rooms=ROOMS)[0]
    assert one()["about"] == {"topic": "secret", "subject": "npc:2"}
    assert "about" not in one(sure=False)
    assert "about" not in one(kind="talk")
    assert "about" not in one(about={"topic": "the-weather", "subject": "npc:2"})
    assert "about" not in one(about={"topic": "secret", "subject": "npc:9"})


def test_a_question_goes_to_the_engine_once_per_message_and_needs_one_houseguest_asked():
    eng = _Engine()
    n = asyncio.run(rd.dispose_asks([(0, ASK)], user="a1", text="where did they go?", roster=ROSTER, client_msg_id="m1", engine=eng))
    assert n == 1 and eng.calls == [("ask", "npc:1", "whereabouts", "npc:2", "ask:m1:0")]
    assert rd.whereabouts_answered("a1", "where did they go?") and not rd.whereabouts_answered("a1", "something else")
    eng = _Engine()
    for ids in ([], ["npc:1", "npc:3"], ["npc:2"]):  # nobody, two, or only the one asked about
        assert asyncio.run(rd.dispose_asks([(0, {**ASK, "targets": {"ids": ids}})], user="a2", text="t", roster=ROSTER, engine=eng)) == 0
    assert not eng.calls


def test_a_message_that_only_asks_walks_nobody(monkeypatch):
    monkeypatch.setattr(rc, "enabled", lambda: True)
    eng = _Engine()
    owned = asyncio.run(rd.dispose_before_narrator("where did they go?", "a3", "m3", engine=eng, reading={"outcome": "read", "proposals": [ASK]}))
    assert owned is True
    assert [c[0] for c in eng.calls] == ["ask", "resolve"] and eng.calls[1][1] == ("move", "bed")
    assert rd.whereabouts_answered("a3", "where did they go?")


def test_a_refused_question_leaves_the_old_paths_in_charge(monkeypatch):
    monkeypatch.setattr(rc, "enabled", lambda: True)
    eng = _Engine("refused")
    owned = asyncio.run(rd.dispose_before_narrator("where did they go?", "a4", "m4", engine=eng, reading={"outcome": "read", "proposals": [ASK]}))
    assert owned is False and not rd.whereabouts_answered("a4", "where did they go?")


def test_a_question_put_after_walking_is_answered_after_the_walk():
    walk = {"kind": "move", "targets": {"ids": [], "room": "living-room"}, "words": "I head through"}
    assert rd.split_asks([walk, ASK]) == ([], [(1, ASK)])
    assert rd.split_asks([ASK, walk]) == ([(0, ASK)], [])


def test_the_engine_call_names_the_tool(monkeypatch):
    seen = []

    async def _call(name, args=None, user=None, **kw):
        seen.append((name, args, user))
        return {"outcome": "answered"}
    monkeypatch.setattr(orwell_engine, "_call", _call)
    asyncio.run(orwell_engine.dispose_ask("npc:1", "secret", "npc:2", user="u", idempotency_key="k"))
    assert seen == [("disposeAsk", {"npcId": "npc:1", "topic": "secret", "subject": "npc:2", "idempotencyKey": "k"}, "u")]

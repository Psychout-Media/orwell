"""ORW-1174 (ORW-1650: the yes itself is the reading's read now): the invitation finder and the commit (open ask, and an invitation made in the player's room). Roles only; a fake engine; no model."""
import asyncio
import importlib
import json

af = importlib.import_module("src.act_first")
pm = importlib.import_module("src.orwell_player_move")
ti = importlib.import_module("src.tool_implementations")

ROSTER = {"npc:k": "Kai Role", "npc:v": "Valerie Role", "npc:j": "Jace Role"}
CTX = {"roster": ROSTER, "present": ["npc:k", "npc:v"], "here": "kitchen", "room_names": {}, "hoh_id": "npc:k", "open_ask": None, "reply_lines": []}


def test_an_invitation_is_an_engine_fact_the_inviter_is_here_or_an_ask_is_open():
    lines = [("npc:k", "Not out there. Upstairs. I'd like to say the rest somewhere with a door on it."), ("npc:v", "Kai, take it easy.")]
    inv = af.find_invite("sure", {**CTX, "reply_lines": lines})
    assert inv and inv["id"] == "npc:k" and inv["room"] == "hoh-room" and inv["source"] == "reply"  # Kai is the HOH: upstairs is their room
    assert af.find_invite("sure", {**CTX, "reply_lines": lines, "present": ["npc:v"]}) is None  # the inviter is not here: a staged invitation
    ask = af.find_invite("sure", {**CTX, "present": [], "open_ask": {"id": "npc:k", "room": "hoh-room"}})
    assert ask and ask["source"] == "ask"
    assert af.find_invite("go join Valerie", {**CTX, "reply_lines": lines}) is None  # the words name someone who did not invite


class FakeEngine:
    def __init__(self, ask=None):
        self.calls = []
        self.room = "kitchen"
        self.ask = ask

    async def get_game_state(self, user=None):
        return {"started": True, "house": [{"id": i, "name": n, "status": "active"} for i, n in ROSTER.items()], **({"openTalkAsk": self.ask} if self.ask else {})}

    async def game_status(self, user=None):
        return {"pending": None, "hoh": {"id": "npc:k", "name": "Kai Role"}}

    async def whereabouts(self, user=None, **kw):
        return {"room": self.room, "present": [{"id": "npc:k", "name": "Kai Role"}], "nearby": [], "roomNames": {}}

    async def ask_to_talk_alone(self, npc, room=None, private=None, expected_beat_seq=None, user=None, invited=None):
        self.calls.append(("ask", npc, room, private, bool(invited)))
        return {"outcome": "accepted", "room": room or "hoh-room", "roomName": "the HOH room"}

    async def resolve_player_move(self, text, key=None, user=None, **kw):
        self.calls.append(("resolve", kw.get("skip")))
        return {}


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _patch_move(monkeypatch, eng):
    async def do_move_to(args, owner=None):
        room = json.loads(args)["room"]
        eng.calls.append(("move", room))
        return {"output": json.dumps({"room": room})}
    monkeypatch.setattr(ti, "do_move_to", do_move_to)


def test_a_yes_to_an_open_ask_goes_through_the_engines_accept(monkeypatch):
    """ORW-1650: the yes is the reading's read (a move after the inviter -> followInvite); the commit is the same `commit_follow`."""
    eng = FakeEngine(ask={"from": {"id": "npc:k", "name": "Kai Role"}, "room": "hoh-room"})
    r = _run(pm.commit_follow({"id": "npc:k", "name": "Kai Role", "room": "hoh-room", "source": "ask"}, "sure Ill walk with you!", "u-ask", engine=eng, here="kitchen", room_names={}))
    assert r and r["committed"]
    assert ("ask", "npc:k", "hoh-room", True, False) in eng.calls  # the open ask is accepted (the room it named): the engine places both, no player-side move, no invited flag
    assert any("on their way with Kai Role" in n for n in r["notes"])


def test_a_yes_to_an_invitation_in_the_room_walks_the_player_then_the_inviter_with_their_consent(monkeypatch):
    eng = FakeEngine()
    _patch_move(monkeypatch, eng)
    r = _run(pm.commit_follow({"id": "npc:k", "name": "Kai Role", "room": "storage-room", "source": "reply"}, "Yeah Letsd go Kai", "u-rep", engine=eng, here="kitchen", room_names={}))
    assert r and r["committed"]
    kinds = [c[0] for c in eng.calls]
    assert kinds.index("move") < kinds.index("ask")
    assert ("move", "storage-room") in eng.calls and ("ask", "npc:k", "storage-room", False, True) in eng.calls


def test_the_phrase_list_slot_is_gone_the_reading_owns_the_yes():
    """ORW-1650: no follow slot runs a yes/go phrase list before the narrator; the chat build wires only the reading, the private-talk slot and act-first."""
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[1] / "routes" / "chat_helpers.py").read_text()
    assert "follow_before_narrator" not in src and not hasattr(pm, "follow_before_narrator") and not hasattr(af, "accept_intent")

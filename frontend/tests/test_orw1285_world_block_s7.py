"""World first, slice S7 (ORW-1285 / TC-2.8): the engine's world block goes to the narrator as the LAST message, and the front end's own location barrier names nobody when it does, so the
narrator gets one list of who is where. The block's must-voice arrivals and departures are excused by the presence check the way the Show Brief's handed-over names are. Roles only, no names."""
import pathlib

from src import world_first_turn as wft
from routes import chat_helpers as ch

HG = ["Houseguest One", "Houseguest Two", "Houseguest Three", "Houseguest Four"]
BLOCK = "THIS TURN: what the player can perceive (engine)\nHere with you: Houseguest One.\nRule: voice it."


def _mp(block=BLOCK, items=None):
    out = {"systemPrompt": "sp"}
    if block is not None:
        out["worldBlock"] = block
    if items is not None:
        out["worldBlockItems"] = items
    return out


def test_stash_pop_is_one_shot_and_per_session():
    wft.stash_block("s1", "u", _mp())
    wft.stash_block("s2", "u2", _mp(block="other"))
    assert wft.has_block("s1") and wft.has_block("s2")
    assert wft.pop_block("s1") == BLOCK
    assert wft.pop_block("s1") is None  # one-shot
    assert wft.pop_block("s2") == "other"


def test_a_turn_without_a_block_clears_the_last_one():
    wft.stash_block("s3", "u3", _mp(items={"mustVoice": [{"name": HG[0], "kind": "arrival"}], "wakes": []}))
    assert wft.stash_block("s3", "u3", _mp(block=None)) is False
    assert not wft.has_block("s3") and wft.must_voice_names("u3") == (set(), set())
    wft.stash_block("s3", "u3", _mp())
    wft.stash_block("s3", "u3", None)  # a failed moment-prompt fetch
    assert wft.pop_block("s3") is None


def test_clear_at_turn_start_forgets_the_block_and_items():
    wft.stash_block("s4", "u4", _mp(items={"mustVoice": [{"name": HG[0], "kind": "departure"}], "wakes": []}))
    wft.clear("s4", "u4")
    assert wft.pop_block("s4") is None and wft.must_voice_names("u4") == (set(), set())


def test_must_voice_names_split_arrivals_and_departures():
    items = {"mustVoice": [{"name": HG[0], "kind": "arrival"}, {"name": HG[1], "kind": "departure"}, {"name": HG[2], "kind": "production"}, {"name": HG[3], "kind": "arrival", "asleep": True}], "wakes": []}
    wft.stash_block("s5", "u5", _mp(items=items))
    assert wft.must_voice_names("u5") == ({HG[0], HG[3]}, {HG[1]})


def _whereabouts():
    return {"room": "kitchen", "present": [{"id": "npc:1", "name": HG[0]}, {"id": "npc:2", "name": HG[1]}],
            "nearby": [{"room": "living-room", "present": [{"id": "npc:3", "name": HG[2]}]}]}


def test_the_barrier_names_nobody_when_the_block_is_on():
    off = ch._whereabouts_barrier_directive(_whereabouts(), [{"id": "npc:4", "name": HG[3]}])
    on = ch._whereabouts_barrier_directive(_whereabouts(), [{"id": "npc:4", "name": HG[3]}], world_block_on=True)
    for n in HG:
        assert n in off  # before S7 (and with the setting off) the barrier lists them
        assert n not in on  # with the block, the block is the one list
    assert "THIS TURN block" in on and "HARD ROSTER" in on and "LOCATION IS GROUNDED BY THE ENGINE" in on
    assert "the list above" not in on


def test_the_barrier_keeps_the_players_move_and_points_it_at_the_block():
    move = {"from": "living-room", "to": "kitchen"}
    on = ch._whereabouts_barrier_directive(_whereabouts(), None, move, world_block_on=True)
    assert "THE PLAYER JUST MOVED" in on and "with exactly the people the THIS TURN block lists" in on


def test_the_presence_check_excuses_the_blocks_must_voice_names():
    wft.stash_block("s6", "u6", _mp(items={"mustVoice": [{"name": HG[2], "kind": "arrival"}, {"name": HG[3], "kind": "departure"}], "wakes": []}))
    state = {"whereabouts": _whereabouts(), "house": [{"name": n} for n in HG]}
    facts = ch._presence_facts(state, user="u6")
    assert HG[2] in facts["exempt"] and HG[3] in facts["exempt_left"]


def test_the_block_is_the_last_message_after_the_hard_constraints():
    src = (pathlib.Path(__file__).resolve().parents[1] / "routes" / "chat_helpers.py").read_text()
    body = src.split("_hard_constraints = pop_framed_hard_constraints(session_id)", 1)[1].split("return ChatContext(", 1)[0]
    assert body.index('"content": _hard_constraints') < body.index("pop_block(session_id)") < body.index('"content": _world_block')
    framing = src.split("_stash_hard_constraints(session_id, mp)  #", 1)[1][:600]
    assert "stash_block(session_id, user, mp)" in framing

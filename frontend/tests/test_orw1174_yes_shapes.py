"""ORW-1174 (reopened): more shapes of a plain yes and of a houseguest's invitation. Roles only; no model."""
import importlib

af = importlib.import_module("src.act_first")

ROSTER = {"npc:k": "Kai Role", "npc:v": "Valerie Role"}


def _ctx(line):
    return {"roster": ROSTER, "present": ["npc:k"], "here": "bedroom", "room_names": {}, "hoh_id": "npc:v", "open_ask": None, "reply_lines": [("npc:k", line)]}


def _accept(text, line="Come sit with me in the kitchen."):
    ctx = _ctx(line)
    inv = af.find_invite(text, ctx)
    return bool(inv and af.accept_intent(text, {**ctx, "invite": inv}))


def test_warmer_plain_yeses_move_the_player():
    for t in ("sure, why not", "sure thing", "of course!", "gladly", "alright, I'd love to", "I'd be glad to", "certainly"):
        assert _accept(t), t


def test_more_ways_a_houseguest_invites_are_read_as_invitations():
    for line in ("Hey, can you come to the bedroom with me?", "Come hang out with me in the yard.", "Sit with me a sec?", "Care to step outside?", "Wanna grab a coffee?"):
        assert af.invite_line(line), line


def test_true_refusals_and_non_invitations_still_pass_through():
    for t in ("no thanks", "sure, but not now", "of course not", "why not later", "I'd love to but I'm busy", "gladly, after I eat"):
        assert not _accept(t), t
    assert not af.invite_line("Nice weather today, isn't it.")
    assert not af.invite_line("I'll sit with the others.")

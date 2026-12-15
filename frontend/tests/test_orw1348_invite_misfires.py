"""ORW-1348: ordinary sentences are not an invitation. (ORW-1650: whether a player line is a YES to one is the reading's read now; the phrase-list accept pins were removed with the list.) Roles only; no model."""
import importlib

af = importlib.import_module("src.act_first")

ROSTER = {"npc:k": "Kai Role", "npc:v": "Valerie Role"}


def _ctx(line):
    return {"roster": ROSTER, "present": ["npc:k"], "here": "bedroom", "room_names": {}, "hoh_id": "npc:v", "open_ask": None, "reply_lines": [("npc:k", line)]}


def _accept(text, line="Come sit with me in the kitchen."):
    """True when the engine fact stands: this houseguest line is an invitation to the player (the yes itself is the reading's)."""
    return bool(af.find_invite(text, _ctx(line)))


NOT_INVITE_LINES = (
    "Come on, you can't be serious.", "Come on, everyone knows you voted for Mia.", "Oh come on, that is not fair.",
    "Come on now, be real.", "Come on, don't do this to me.", "Come to think of it, I never saw the vote.",
    "Go figure, she picked him again.", "Let's take a vote.", "Let's get real, you are a snake.", "Let's find out who is lying.",
    "Do you have a minute to explain why you did that?", "I need you to be honest.", "Why would you come in here and lie?",
    "Come here often?", "Sit tight, I'll be right back inside.", "I can walk it back if you want me to.",
    "Let's not go there.", "Let's get one thing straight.", "I need you to calm down.", "I need you to listen to me.",
    "I just want to say it out loud: I feel alone in here.", "Leave me alone, I don't want to talk.", "Let's find a way to win this.",
    "Come on over to my side of the argument.", "Come out with it already.", "Come in handy, that veto.", "You come across as fake.", "Come in second and you're out.",
    "Let's talk numbers, who has the votes?", "Let's go to commercial, folks.", "I need you on my side.", "I wanna go home.", "Let's grab a drink and cheer.",
    "Let's head off any drama.", "Let's step up the game.", "I'd walk and talk if I could.", "I don't want to talk about it.", "Let's face it, you're nervous.",
    "Come and get it, the pizza is here.", "Did you really come out of that room smiling?", "Let's take it one day at a time.",
)

REAL_INVITES = (
    "Come with me.", "Come upstairs with me.", "Come on up, I want to talk.", "Come on in.", "Come outside for a minute.",
    "Follow me.", "Walk with me.", "Let's go talk upstairs.", "Let's talk in private.", "Got a minute to talk?",
    "Can we talk?", "Can I steal you for a sec?", "I need you for a minute.", "Come sit with me in the kitchen.",
    "Let's take a walk.", "Let's step outside.", "Let's head to the yard.", "Join me on the couch.", "Come on, let's go.",
    "Come on, follow me upstairs.",
)

def test_ordinary_houseguest_lines_are_not_invitations():
    bad = [ln for ln in NOT_INVITE_LINES if af.invite_line(ln)]
    assert not bad, bad


def test_ordinary_houseguest_lines_do_not_let_a_yes_move_the_player():
    bad = [ln for ln in NOT_INVITE_LINES if _accept("sure", ln)]
    assert not bad, bad


def test_real_invitations_are_still_invitations():
    bad = [ln for ln in REAL_INVITES if not af.invite_line(ln)]
    assert not bad, bad

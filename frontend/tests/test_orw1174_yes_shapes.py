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


# ── review fixes (#3564): ordinary talk must never read as an invitation, and loose words must never read as a yes ──
NOT_INVITES = (
    "Go ahead and be honest with me.", "Don't go getting upset with me.", "Chill, you can be straight with me.",
    "Walk me through it, you were fine with me.", "Sit down, I'm done being mad with me.",
    "Sure, whatever you say, just be nice with me.", "I won't go easy with me around, okay.",
    "Why are you so angry with me?", "You can sit there and stay mad with me all day.",
    "Yeah, ok, go on, tell me what you think of the vote.", "Be real with me, who did you vote for.",
    "Chill out, nobody is playing games with me.", "Sure, I'll go over the numbers again.",
)


def test_ordinary_talk_with_me_is_not_an_invitation():
    for line in NOT_INVITES:
        assert not af.invite_line(line), line
        assert not _accept("sure", line), line
        assert not _accept("yeah", line), line


def test_loose_words_are_not_a_yes():
    for t in ("sure, why?", "yeah why", "yes not", "ok thing", "sure to", "I'd be to", "okay happy", "sure?", "yes, but why",
              "ok love", "yeah be", "sure of", "yes I'd", "sure, why not?", "yes, not really"):
        assert not _accept(t), t


def test_closed_list_yeses_still_move_the_player():
    for t in ("sure, why not", "yes, I'd love to", "ok let's go", "sure, lead the way", "yeah, happy to", "of course", "ok, of course!",
              "yes please", "sounds good", "yes, I'd be happy to", "sure thing, lets go"):
        assert _accept(t), t


def test_real_invitations_in_closed_shapes():
    for line in ("Come with me.", "Walk with me.", "Sit with me by the pool.", "Hang out with me in the yard?", "Shall we go upstairs?",
                 "Do you want to sit with me?", "Let's go outside.", "Wanna step outside?", "Can you come to the bedroom with me?"):
        assert af.invite_line(line), line


def test_ordinary_player_sentences_do_not_accept():
    for t in ("sure you did", "yeah I voted with the group", "ok so who is going to win", "go figure", "sit tight, nothing to worry about",
              "yeah, nobody is happy about that", "sure, I know why", "ok, I'll think about it", "yes and no", "sure, to be honest I was hoping for nominations"):
        assert not _accept(t), t

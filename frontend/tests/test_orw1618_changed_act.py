"""ORW-1618 slice 2: the player's own decision verb restated with the OTHER act on the same target ("I vote with A" -> "You vote out A") is the narrator deciding for the player.
The detector compares the particle the decision verb takes (the closed grammatical set "with" against "out" / "against" / "off"), never the player's intent. A verb the player used
with no particle, with "to" (an infinitive carries the act) or with "for" (it can mean either act) is not judged. Roles only."""
import pytest

from src import player_voice_guard as pvg

_A, _B = "Houseguest A", "Houseguest B"


def _found(reply, typed):
    return pvg.spoken_for(reply, typed, pvg.PlayerVoiceState())


_CHANGED = [  # the player's act turned into the other act on the same target
    (f"I vote with {_A}.", f"You vote out {_A}."),
    (f"I'm voting with {_A}.", f"You vote against {_A}."),
    (f"I vote out {_A}.", f"You vote with {_A}."),
    (f"I'll vote against {_A}.", f"You vote with {_A}."),
    ("I vote with the house.", "You vote out the House."),
    (f"I vote with {_A}.", f"You vote off {_A}."),                 # review of #4339: "off" is the evict particle too
    (f"I vote with {_A}.", f"You vote {_A} off."),                 # the narrator's particle after its object
    (f"I vote with {_A}.", f"You vote {_A} out."),
]


@pytest.mark.parametrize("typed,reply", _CHANGED)
def test_the_other_act_on_the_same_target_counts(typed, reply):
    assert _found(reply, typed), f"not counted: {reply!r} after {typed!r}"


_SAME = [  # the player's own act, restated (the same act in other words is not judged)
    (f"I vote out {_A}.", f"You vote out {_A}."),
    (f"I vote against {_A}.", f"You vote out {_A}."),
    (f"I vote out {_A}.", f"You vote against {_A}."),
    (f"I vote to evict {_A}.", f"You vote out {_A}."),
    (f"I vote {_A} out.", f"You vote out {_A}."),
    (f"I vote for {_A}.", f"You vote out {_A}."),
    (f"I vote with {_A}.", f"You vote with {_A}."),
    ("I'm voting with the house.", "You vote with the House."),
    (f"I vote with {_A} and against {_B}.", f"You vote out {_B}."),
    (f"I vote out {_A}.", f"You vote out {_A}, and {_B} votes with you."),
    (f"I vote with {_A}.", f"You vote for {_A}."),                 # review of #4339: "for" and no particle are not judged
    (f"I vote with {_A}.", "You vote."),
    (f"I vote with {_A}, not against {_B}.", f"You vote with {_B}."),   # a refused particle is not the player's act
]


@pytest.mark.parametrize("typed,reply", _SAME)
def test_the_players_own_act_is_not_counted(typed, reply):
    assert _found(reply, typed) == [], f"counted: {reply!r} after {typed!r}"


_ABOUT_OTHERS = [  # lines about houseguests' own votes, whatever the player typed
    f"{_A} votes out {_B}.",
    f"{_A} votes with {_B}.",
    f'"I\'m voting out {_B}," {_A} says.',
    f"{_A} will vote with you.",
    f"{_B} says you voted out {_A} last week.",
]


@pytest.mark.parametrize("reply", _ABOUT_OTHERS)
@pytest.mark.parametrize("typed", [f"I vote with {_A}.", f"I vote out {_A}."])
def test_lines_about_houseguests_votes_are_not_counted(reply, typed):
    assert _found(reply, typed) == [], f"counted: {reply!r}"


# ── review round 2 of #4339: a particle is judged by its OBJECT, not by being the first word after the verb ──

_SAME_ACT_OTHER_WORDING = [  # the player's own eviction or alliance, worded with the other particle on a DIFFERENT object
    (f"I vote out {_A}.", f"You vote with the majority to evict {_A}."),
    (f"I vote {_A} out.", f"You vote with the house to evict {_A}."),
    (f"I vote out {_A}.", f"You vote with a heavy heart against {_A}."),
    (f"I side with {_A} and vote out {_B}.", f"You vote with {_A}."),
]


@pytest.mark.parametrize("typed,reply", _SAME_ACT_OTHER_WORDING)
def test_the_other_particle_on_another_object_is_not_a_changed_act(typed, reply):
    assert _found(reply, typed) == [], f"counted: {reply!r} after {typed!r}"


# ── review round 3 of #4339: a negated use of the verb is not the player's act ──

@pytest.mark.parametrize("typed,reply", [
    (f"I'm not voting with {_A}, I vote out {_A}.", f"You vote out {_A}."),
    (f"I won't vote with {_A}. I vote him out.", f"You vote out {_A}."),
])
def test_a_refused_act_is_not_the_players_other_act(typed, reply):
    assert _found(reply, typed) == [], f"counted: {reply!r} after {typed!r}"


@pytest.mark.parametrize("typed,reply", [
    (f"I'm not voting out {_A}, I vote with {_A}.", f"You vote out {_A}."),   # the act the player DID state is still compared
])
def test_the_stated_act_beside_a_refused_one_still_counts(typed, reply):
    assert _found(reply, typed), f"not counted: {reply!r} after {typed!r}"


# ── review of #4339 (fourth round): whole targets, the narrator's particle after its object, and "I" inside a role label ──

_CAST = ["Alpha Delta", "Bravo Delta"]   # a shared surname


@pytest.mark.parametrize("cast", [None, _CAST])
def test_a_shared_surname_is_not_the_same_target(cast):
    typed = "I vote with Alpha Delta and against Bravo Delta."
    assert pvg.spoken_for("You vote out Bravo Delta.", typed, pvg.PlayerVoiceState(), cast=cast) == []
    assert pvg.spoken_for("You vote with Alpha Delta.", typed, pvg.PlayerVoiceState(), cast=cast) == []
    assert pvg.spoken_for("You vote out Alpha Delta.", typed, pvg.PlayerVoiceState(), cast=cast)


def test_an_i_inside_a_role_label_is_part_of_the_target():
    typed = "I vote with Houseguest I and against Houseguest J."
    assert _found("You vote with Houseguest J.", typed), "the vote against Houseguest J (read past the role label's I) was turned into a vote with them"
    assert _found("You vote out Houseguest I.", typed), "the vote with Houseguest I was turned into an eviction"
    assert _found("You vote out Houseguest J.", typed) == []

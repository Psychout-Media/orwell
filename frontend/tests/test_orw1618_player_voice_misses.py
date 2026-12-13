"""ORW-1618 (follow-ups to ORW-1253 from the independent review of #4326): shapes the player-voice detector still misjudged. Each is read by grammar and the cast list, never by a list of
phrases about what the player meant. Driven through the detector the one check calls (`spoken_for`, the `player-voice` rule) and through the rule itself with a snapshot cast.

Roles only: the cast is made of role labels. "Will" is the one exception: the shape under test is an everyday word ("will") that is also a houseguest's first name."""
import pytest

from src import player_voice_guard as pvg

_A, _B = "Houseguest A", "Houseguest B"
# a shared surname (Delta), a hyphenated first name, and a first name that is also an everyday word
_CAST = ["Alpha Delta", "Bravo Delta", "Charlie Echo", "Will Foxtrot", "Kilo-Lima Mike"]


def _found(reply, typed, cast=None):
    return pvg.spoken_for(reply, typed, pvg.PlayerVoiceState(), cast=cast)


# ── the misses: each was a wrong answer on #4326's head ──

_MISSED = [  # (player typed, narrator wrote, cast): speaking for the player, but not counted
    ("I wait.", f"You feel betrayed by {_A}.", None),                                   # 1. a feeling settled for the player, with its cause
    ("I wait.", "You feel hurt by the joke.", None),
    ("I'm not sure yet.", f"You've decided to vote out {_A}.", None),                   # 2. a decision in the perfect tense
    ("I'm not sure yet.", f"You have decided to vote out {_A}.", None),
    ("I wait.", "You've decided.", None),
    ("I'm not sure yet.", f"You've agreed to work with {_A}.", None),
    ("I vote out Charlie.", "You vote out Kilo-Lima.", _CAST),                          # 3. a hyphenated name the player never typed
    ("I vote out Charlie.", "You vote out Kilo-Lima.", None),
    ("I vote out Alpha.", "You vote out Delta.", _CAST),                                # 4. a shared surname alone does not say it is the one the player named
    ("I will vote out the nominee.", "You vote out Will Foxtrot.", _CAST),              # 6. "will" in the player's sentence is a modal, not the houseguest
    ("I will vote out the nominee.", "You vote out Will.", _CAST),
    ("i will vote out the nominee", "You vote out Will.", None),
    (f"I wait.", f"You and {_A} nod.", None),                                          # 7. a gesture by a subject that includes the player
    (f"I wait.", f"You and {_A} and {_B} nod at each other.", None),
    (f"I wait.", f"You and {_A} agree to a final two.", None),
]


@pytest.mark.parametrize("typed,reply,cast", _MISSED)
def test_a_missed_shape_now_counts(typed, reply, cast):
    assert _found(reply, typed, cast), f"not counted: {reply!r} after {typed!r}"


_WRONGLY_FLAGGED = [  # (player typed, narrator wrote, cast): the player's own act restated, counted as if the narrator made it up
    ("I vote out Kilo-Lima.", "You vote out Kilo-Lima.", _CAST),                         # 3. the hyphenated name the player typed
    ("I vote out Kilo-Lima.", "You vote out Kilo-Lima.", None),
    ("I vote out Kilo-Lima.", "You vote out Kilo-Lima Mike.", _CAST),
    ("I vote out Echo.", "You vote out Echo.", _CAST),                                   # 5. the player typed a unique surname
    ("I vote out Echo.", "You vote out Charlie Echo.", _CAST),
    ("I agree to the deal.", f"You agree to the deal and {_A} and {_B} nod.", None),      # 7. "and A and B nod" opens another clause; they are not targets
    ("I agree to the deal.", "You agree to the deal and Alpha and Charlie nod.", _CAST),
]


@pytest.mark.parametrize("typed,reply,cast", _WRONGLY_FLAGGED)
def test_the_players_own_act_is_not_counted(typed, reply, cast):
    assert _found(reply, typed, cast) == [], f"counted: {reply!r} after {typed!r}"


# ── the negative set: what the narrator legitimately says about houseguests, and about the record, is never counted ──

_NARRATOR_OK = [
    f"{_A} feels betrayed by {_B}.",
    f"{_A} feels hurt by what you said.",
    f'"I feel betrayed by you," {_A} says.',
    f"{_A} tells you she feels betrayed by {_B}.",
    f"{_A} has decided to vote out {_B}.",
    f"{_A}'s decided. She is voting out {_B}.",
    f"{_A} and {_B} have agreed to work together.",
    f'"You\'ve decided, then?" {_A} asks.',
    f"{_A} says you've decided too fast.",
    f"{_A} and {_B} nod.",
    f"{_B} and {_A} nod at you.",
    "Alpha and Charlie nod.",
    "Kilo-Lima nods at you.",
    "Kilo-Lima Mike has decided to vote out Alpha.",
    "Will Foxtrot will vote out Charlie Echo.",
    f"{_A} will vote out {_B}.",
    "Delta is on the block.",
    "You've voted with the majority every week.",                                      # a recollection of the record, not a decision made now
    f"You and {_A} are on the block.",                                                 # a fact of the board, not an act
]


@pytest.mark.parametrize("reply", _NARRATOR_OK)
@pytest.mark.parametrize("cast", [None, _CAST])
def test_lines_about_houseguests_are_not_counted(reply, cast):
    assert _found(reply, "I wait.", cast) == [], f"counted: {reply!r}"


def test_the_one_check_rule_counts_the_misses_with_the_snapshot_cast():
    from src.one_check_rules import player_voice as rule

    class _Ctx:
        player_msg = "I will vote out the nominee."
    snap = {"house": [{"name": n} for n in _CAST]}
    assert rule.player_voice_hits("You vote out Will Foxtrot.", snap, _Ctx())
    _Ctx.player_msg = "I vote out Echo."
    assert rule.player_voice_hits("You vote out Charlie Echo.", snap, _Ctx()) == []

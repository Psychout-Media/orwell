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
    ("I agree to the deal.", "You agree to the deal and Alpha in the kitchen cheers.", _CAST),   # follow-up: a name plus a place phrase and then a verb is a new clause's subject
    ("I agree to the deal.", f"You agree to the deal and {_A} and {_B} in the kitchen cheer.", None),
]


_STILL_COUNTED_WITH_MODIFIER = [  # (player typed, narrator wrote, cast): a modifier that closes the object keeps the chain of targets (the control for the follow-up above)
    ("I agree to the deal.", "You agree to the deal and Alpha and Charlie before the ceremony.", _CAST),
    ("I agree to the deal.", "You vote out Alpha and Charlie for the whole week.", _CAST),
]


@pytest.mark.parametrize("typed,reply,cast", _STILL_COUNTED_WITH_MODIFIER)
def test_a_modifier_that_ends_the_object_keeps_its_targets(typed, reply, cast):
    assert _found(reply, typed, cast), f"not counted: {reply!r} after {typed!r}"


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


# ── review of #4338 (fix first): each row was a wrong answer on #4338's first head ──

_CAST2 = _CAST + ["India Grant", "Écho Romeo"]   # a surname that is also an everyday word; an accented first letter

_RECAPS = [  # the perfect tense used for the record, or for a commitment to nothing: not a decision made now
    "You've agreed to every deal so far.",
    "This season, you've agreed to two deals.",
    f"You've promised to protect {_A} since week one.",
    "You've volunteered to be a pawn twice now.",
    "You've committed to nothing yet.",
    "You've agreed to 3 deals.",                       # review round 3: a count in digits is a count too
]


@pytest.mark.parametrize("reply", _RECAPS)
@pytest.mark.parametrize("cast", [None, _CAST2])
def test_a_perfect_that_recaps_the_record_is_not_a_decision(reply, cast):
    assert _found(reply, "I wait.", cast) == [], f"counted: {reply!r}"


_REVIEW_MISSED = [  # (typed, reply, cast): speaking for the player, but not counted on the first head
    ("I vote out Charlie, not Grant.", "You vote out India Grant.", _CAST2),         # 2. a surname the player typed but did not choose
    ("i grant charlie safety and vote out alpha", "You vote out India Grant.", _CAST2),   # 2. an everyday word that is also a surname
    ("i will vote out charlie", "You vote out Charlie with Will.", _CAST2),          # 3. "will" in the helper slot is still not the houseguest
    ("I wait.", "You and Écho nod.", _CAST2),                                   # 4. an accented first letter is a name
    ("I wait.", "You and Écho nod.", None),
]


@pytest.mark.parametrize("typed,reply,cast", _REVIEW_MISSED)
def test_review_missed_shapes_count(typed, reply, cast):
    assert _found(reply, typed, cast), f"not counted: {reply!r} after {typed!r}"


_REVIEW_WRONGLY_FLAGGED = [  # (typed, reply, cast): not speaking for the player, but counted on the first head
    ("I vote out Grant.", "You vote out India Grant.", _CAST2),                      # 2. the surname IS the player's typed target
    ("me and will vote out charlie", "You vote out Charlie with Will.", _CAST2),     # 3. "will" joined to the player in the actor slot is the houseguest
    ("I wait.", "You and I nod.", None),                                              # 4. "I" is not a name
    ("I vote out Charlie.", "You vote out Charlie-and Alpha nods.", _CAST2),          # 5. a dash glued between a name and a lower-case word is not a hyphenated name
    ("I vote out Kilo Lima.", "You vote out Kilo-Lima.", _CAST2),                     # 5. "Kilo-Lima" is the "Kilo Lima" the player typed
    ("I vote out Kilo Lima.", "You vote out Kilo-Lima.", None),
]


@pytest.mark.parametrize("typed,reply,cast", _REVIEW_WRONGLY_FLAGGED)
def test_review_wrongly_flagged_shapes_are_not_counted(typed, reply, cast):
    assert _found(reply, typed, cast) == [], f"counted: {reply!r} after {typed!r}"


# ── review round 2 of #4338: each row was a wrong answer on 355100d6f ──

_DECISIONS_WITH_RECAP_WORDS = [  # a decision made now, with a word that also appears in recaps: still a decision
    f"You've agreed to a final two with {_A}.",
    f"You've decided to vote out {_A} before the ceremony.",
    f"You've decided to vote out {_A} this week.",
    "You've chosen to trust all of them.",
    "You've decided to flip, and nobody knows yet.",
    f"You've decided to vote 2-1 to evict {_A}.",
]


@pytest.mark.parametrize("reply", _DECISIONS_WITH_RECAP_WORDS)
def test_a_decision_with_a_recap_word_elsewhere_still_counts(reply):
    assert _found(reply, "I'm not sure yet."), f"not counted: {reply!r}"


_CAST3 = ["Kilo-Lima Mike", "Kilo Sierra"]   # a hyphenated first name and a first name equal to its first part


@pytest.mark.parametrize("typed,reply,cast", [
    ("I vote out Kilo Sierra.", "You vote out Kilo-Lima.", _CAST3),
    ("I vote out Kilo.", "You vote out Kilo-Lima.", _CAST3),
    ("I vote out Kilo.", "You vote out Kilo-Lima.", None),
])
def test_a_hyphenated_name_is_not_its_first_part(typed, reply, cast):
    assert _found(reply, typed, cast), f"not counted: {reply!r} after {typed!r}"


@pytest.mark.parametrize("typed,reply,cast", [
    ("I vote out Kilo-Lima.", "You vote out Kilo-Lima.", _CAST3),
    ("I vote out Kilo Lima.", "You vote out Kilo-Lima.", _CAST3),
    ("I vote out Kilo Sierra.", "You vote out Kilo Sierra.", _CAST3),
    ("I vote out Charlie and then Grant.", "You vote out India Grant.", _CAST2),   # 4. "and then" joins a second target
])
def test_round_two_players_own_target_is_not_counted(typed, reply, cast):
    assert _found(reply, typed, cast) == [], f"counted: {reply!r} after {typed!r}"


def test_a_long_player_message_is_read_in_bounded_time():
    import time
    typed = ("vote Charlie and " * 2700)[:32000]   # one long clause: many decision verbs, each with a long joined object
    reply = "You vote out India Grant. You vote out Alpha Delta."
    t0 = time.perf_counter()
    got = _found(reply, typed, _CAST2)
    assert time.perf_counter() - t0 < 2.0   # a generous guard; the result is what is checked
    assert [k for k, _ in got] == ["decision", "decision"], got   # neither houseguest is one the player chose


# ── review round 3 of #4338: each row was a wrong answer on e6a58f133 ──

_CAST4 = _CAST + ["Juliet-Ann Sierra", "Alpha Romeo"]   # a hyphenated first name typed with a space; two houseguests who share a first name

_ROUND3_MISSED = [  # (typed, reply, cast): speaking for the player, but not counted
    ("I vote out Alpha.", "You vote out Alpha and Bravo before the ceremony.", _CAST),         # an added target followed by more of the clause
    ("I vote out Alpha.", "You vote out Alpha and Bravo before the ceremony.", None),
    ("I agree to work with Alpha.", "You agree to work with Alpha and Bravo for the week.", None),
    ("I wait.", "You have decided, at last, to vote out Alpha.", None),                        # a perfect followed by a comma or a colon
    ("I wait.", "You've decided: Alpha goes.", None),
    ("I trust Alpha, not Bravo.", "You can't trust Alpha.", None),                             # the player's "not" was about someone else, not the feeling
    ("I vote out Alpha Delta.", "You vote out Alpha Romeo.", _CAST4),                          # the same first name, a different full name
    ("i wait and will vote out charlie", "You vote out Will Foxtrot.", _CAST),                 # "and will" joins a verb, not a co-actor
    ("I wait.", "You and Alpha both nod.", None),                                              # a coordinated subject with "both"
    ("I wait.", f"You and {_A} each nod.", None),
]


@pytest.mark.parametrize("typed,reply,cast", _ROUND3_MISSED)
def test_round_three_missed_shapes_count(typed, reply, cast):
    assert _found(reply, typed, cast), f"not counted: {reply!r} after {typed!r}"


_ROUND3_WRONGLY_FLAGGED = [  # (typed, reply, cast): the player's own act restated, but counted
    ("i vote out will and agree to the deal", "You vote out Will.", _CAST),                   # "will" is the first act's target, not the second's helper
    ("I vote out Sierra.", "You vote out Juliet Ann Sierra.", _CAST4),                         # the spaced spelling of a hyphenated cast name
    ("x " * 2500 + "I vote out Echo.", "You vote out Charlie Echo.", _CAST),                  # a choice late in a long message
    ("I vote out Alpha Romeo.", "You vote out Alpha Romeo.", _CAST4),
]


@pytest.mark.parametrize("typed,reply,cast", _ROUND3_WRONGLY_FLAGGED, ids=["will-is-the-target", "spaced-hyphenated-name", "late-in-a-long-message", "same-full-name"])
def test_round_three_players_own_act_is_not_counted(typed, reply, cast):
    assert _found(reply, typed, cast) == [], f"counted: {reply!r} after {typed[-40:]!r}"


# ── after the rebase onto #4326's 6ab0cdb28: a lone surname in the reply is the player's only when it is their chosen target (this PR's rule, kept over #4326's looser one) ──

_CAST5 = _CAST + ["India Grant", "Will Hotel"]


@pytest.mark.parametrize("typed,reply,flagged", [
    ("I vote out Charlie, not Grant.", "You vote out Grant.", True),           # a surname the player refused
    ("i grant charlie safety and vote out alpha", "You vote out Grant.", True),  # an everyday word that is also a surname
    ("I like Hotel. I vote out Charlie.", "You vote out Hotel.", True),         # typed, but not as the vote's target
    ("I vote out Grant.", "You vote out Grant.", False),                        # the player's chosen target
    ("I vote out Delta.", "You vote out Delta.", False),                        # a shared surname the player typed, repeated as it is
    ("we will see. i vote out charlie", "You vote out Will.", True),           # #4326's modal rule: "will" after a subject is not the houseguest
])
def test_a_lone_surname_after_the_rebase(typed, reply, flagged):
    assert bool(_found(reply, typed, _CAST5)) is flagged, (typed, reply)

# ── review round 3 (carried to #4339): "since" meaning "because", "one" / "both", and a closing "ever since" ──

@pytest.mark.parametrize("reply", [
    f"You've decided to vote out {_A} since he lied.",
    f"You've agreed to one more deal with {_A}.",
    f"You've agreed to both of {_A}'s terms.",
])
def test_round_three_decisions_count(reply):
    assert _found(reply, "I'm not sure yet."), f"not counted: {reply!r}"


@pytest.mark.parametrize("reply", [
    "You've agreed to it, ever since.",
    "You've agreed to it ever since.",
    "You've stuck to the plan since then, and you've agreed to it since day one.",
])
def test_round_three_recaps_do_not_count(reply):
    assert _found(reply, "I wait.") == [], f"counted: {reply!r}"


# ── review of #4339: each row was a wrong answer on d46de2131 ──

@pytest.mark.parametrize("typed,reply,cast", [
    ("i will vote out will", "You vote out Will.", _CAST),                    # the target "will" is typed, even with "will" also the helper
    ("I vote out Echo.", "You vote out Charlie Echo.", _CAST),
])
def test_review_4339_players_own_target_is_not_counted(typed, reply, cast):
    assert _found(reply, typed, cast) == [], f"counted: {reply!r} after {typed!r}"


@pytest.mark.parametrize("typed,reply", [
    ("I don't trust Alpha, but I trust Bravo.", "You can't trust Bravo."),     # the negative was about Alpha, not Bravo
    ("I trust Bravo but I don't trust Alpha.", "You can't trust Bravo."),
])
def test_review_4339_a_feeling_reversed_counts(typed, reply):
    assert _found(reply, typed), f"not counted: {reply!r} after {typed!r}"


@pytest.mark.parametrize("reply", [
    f"You've promised to protect {_A} since yesterday.",
    f"You've promised to protect {_A} since last week.",
])
def test_review_4339_since_a_time_is_a_recap(reply):
    assert _found(reply, "I wait.") == [], f"counted: {reply!r}"


def test_the_delivered_reply_counter_reads_the_same_cast_as_the_rule(monkeypatch):
    """The counter peeks the cached game state for the house list, so it judges a name the way the promoted rule does."""
    from src import agent_loop, engine_read_cache
    state = {"started": True, "house": [{"name": n, "status": "active"} for n in _CAST]}
    monkeypatch.setattr(engine_read_cache, "peek", lambda name, owner, *a, **k: {f: state[f] for f in (k.get("fields") or state) if f in state})
    notes = []
    monkeypatch.setattr(agent_loop, "_note_belt", lambda owner, belt, n=1: notes.append((belt, n)))
    agent_loop._count_spoken_for("You vote out Charlie Echo.", "u", "I vote out Echo.")
    assert notes == [], "the player's own target, named by its unique surname, was counted"
    agent_loop._count_spoken_for("You vote out Will Foxtrot.", "u", "I will vote out the nominee.")
    assert notes == [("player-spoken-for", 1)]


def test_a_long_run_of_one_feeling_verb_is_read_in_linear_time():
    """ORW-1618 follow-up: "I don't trust trust trust ..." re-read the whole tail for every use of the verb (6 s at 96k characters)."""
    import time
    from src.player_voice_guard import _player_said_negative_feeling
    typed = "I " + "don't trust " * 4000   # every use carries its own negative, so every use reads its target
    t0 = time.perf_counter()
    _player_said_negative_feeling("trust", ["Houseguest", "A"], typed)
    assert time.perf_counter() - t0 < 3


def test_the_negative_feeling_still_covers_its_own_target():
    from src.player_voice_guard import _player_said_negative_feeling
    assert _player_said_negative_feeling("trust", ["Alpha"], "I don't trust Alpha.")
    assert not _player_said_negative_feeling("trust", ["Bravo"], "I don't trust Alpha.")


# ── review of #4338, rounds 5-6 ──

def test_a_recap_set_off_by_commas_is_not_a_new_decision():
    assert not _found("You've volunteered, twice now, to be a pawn.", "I wait.")


def test_a_percentage_is_a_commitment_not_a_count_of_past_acts():
    assert _found("You've committed to 100% loyalty to Houseguest A.", "I wait.")
    assert not _found("You've agreed to 3 deals so far.", "I wait.")


def test_a_time_word_after_the_particle_is_not_the_object_of_the_vote():
    assert _found("You vote with Alpha.", "I vote Alpha out tonight.", _CAST)       # reverses the stated vote
    assert not _found("You vote out Alpha.", "I vote Alpha out tonight.", _CAST)    # restates it


def test_another_houseguests_vote_does_not_change_what_the_player_stated():  # the player's own act is the support; restating it passes
    assert not _found("You vote with Alpha.", "I vote with Alpha, and Bravo votes out Alpha.", _CAST)


def test_a_later_use_of_the_feeling_does_not_excuse_a_reversed_one():
    assert _found("You can't trust Bravo.", "I don't trust Alpha but I trust Bravo.", _CAST)
    assert not _found("You can't trust Alpha.", "I don't trust Alpha but I trust Bravo.", _CAST)


def test_each_joined_target_is_judged_on_its_own_act():
    assert _found("You vote out Alpha and Bravo.", "I vote with Alpha and against Bravo.", _CAST)
    assert not _found("You vote with Alpha and out Bravo.", "I vote with Alpha and against Bravo.", _CAST)


def test_a_compound_time_phrase_does_not_hide_an_added_target():
    assert _found("You vote out Alpha and Bravo before the eviction ceremony.", "I vote out Alpha.", _CAST)
    assert not _found("You vote out Alpha and Bravo before the eviction ceremony.", "I vote out Alpha and Bravo.", _CAST)

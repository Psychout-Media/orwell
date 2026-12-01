"""ORW-1211 — before the board has an outcome, a DENIAL, a FUTURE or a QUESTION about it is not a fabricated claim.

A houseguest reassuring the player that nobody has been nominated yet was cut by the pre-ceremony board-absence
check, because the nomination pattern matches the word, not the assertion. The check may only raise a question
engine state answers: did the narration ASSERT the outcome? Negations, futures, questions and speculation do not.
A true fabrication (asserted as done) is still caught. Roles only; the sentences are invented.
"""
import importlib

import pytest

ch = importlib.import_module("routes.chat_helpers")
LIVE = {"phase": "premiere"}

NOMINATION_NON_CLAIMS = [
    "Nobody has been nominated yet, and nobody has been burned either.",
    "No one is on the block yet, relax.",
    "Nothing is decided; nobody's been nominated.",
    "You haven't been nominated, so breathe.",
    "Nobody here has been nominated, it's night one.",
    "Has anyone been nominated?",
    "Who gets nominated tomorrow is anyone's guess.",
    "When the HOH nominates, we will see who she trusts.",
    "I bet the HOH nominates the loudest person in the room.",
    "He won't nominate you, I'm sure.",
    "The nominees will be named at the ceremony.",
    "Nobody is going to be on the block tonight.",
    "I wonder who ends up on the block.",
    "She hasn't nominated anyone.",
    "We'll see who gets put on the block tomorrow.",
    "Let's not talk about who goes on the block.",
]
NOMINATION_CLAIMS = [
    "The HOH nominated you an hour ago.",
    "You're on the block.",
    "She nominates you and the HOH's ally.",
    "Nobody was surprised when she nominated you.",
    "Nobody told me she nominated you.",
    "The HOH nominated the player, not the other houseguest.",
    "She put you on the block this morning.",
    "I can't believe she nominated you.",
    "It isn't a secret she nominated you.",
    "The HOH, who nominated you, smiles.",
    "She doesn't care, she put you on the block.",
]
VETO_NON_CLAIMS = [
    "Nobody has won the veto yet.",
    "No one wins the veto tonight, there is no veto yet.",
    "Has anyone won the veto?",
    "Whoever wins the veto tomorrow is safe.",
    "I bet the player wins the veto.",
    "You haven't won the power of veto.",
    "Nobody is the veto holder yet.",
    "The veto holder will be decided later.",
    "Nobody has won the veto, relax.",
    "There's no veto holder yet.",
]
VETO_CLAIMS = [
    "The HOH wins the veto.",
    "You won the veto.",
    "He wins the power of veto this afternoon.",
    "Nobody expected it, but the nominee wins the veto.",
    "You're the new veto holder.",
    "The new veto holder is the player.",
    "She wins the Power of Veto and looks smug.",
    "Nobody told me the nominee wins the veto.",
]
EVICTION_NON_CLAIMS = [
    "Nobody has been evicted yet.",
    "No one is evicted on night one.",
    "Has anyone been evicted?",
    "You haven't been evicted, relax.",
    "Nobody was voted out; it is the first night.",
    "I bet the HOH nominates the player first.",
    "Someone will be evicted on Thursday.",
    "Nobody is going to be voted out tonight.",
    "I wonder who is evicted first.",
]
EVICTION_CLAIMS = [
    "The player was evicted last night.",
    "The nominee is evicted from the house.",
    "She was voted out by the whole house.",
    "Nobody was ready when the evictee comes down the stairs.",
    "The nominee is sent home.",
    "The vote has been read.",
    "The nominee is out of the house.",
    "Nobody told me the nominee is evicted.",
]
HOH_NON_CLAIMS = ["Nobody has won HOH yet.", "Has anyone won HOH?", "No one is the new HOH yet."]
HOH_CLAIMS = ["The player won HOH.", "She is the new HOH."]


@pytest.mark.parametrize("s", NOMINATION_NON_CLAIMS + VETO_NON_CLAIMS + EVICTION_NON_CLAIMS + HOH_NON_CLAIMS)
def test_non_claims_pass_untouched_with_an_empty_board(s):
    assert ch._unbacked_outcome_absent(s, LIVE) is None, s


@pytest.mark.parametrize("s", NOMINATION_CLAIMS)
def test_true_nomination_fabrications_are_still_caught(s):
    assert "NOMINATION" in (ch._unbacked_outcome_absent(s, LIVE) or ""), s


@pytest.mark.parametrize("s", VETO_CLAIMS)
def test_true_veto_fabrications_are_still_caught(s):
    assert "VETO" in (ch._unbacked_outcome_absent(s, LIVE) or ""), s


@pytest.mark.parametrize("s", EVICTION_CLAIMS)
def test_true_eviction_fabrications_are_still_caught(s):
    assert "EVICTION" in (ch._unbacked_outcome_absent(s, LIVE) or ""), s


@pytest.mark.parametrize("s", HOH_CLAIMS)
def test_true_hoh_fabrications_are_still_caught(s):
    assert "HEAD OF HOUSEHOLD" in (ch._unbacked_outcome_absent(s, LIVE) or ""), s


def test_a_denial_next_to_a_fabrication_in_one_reply_still_cuts():
    t = "Nobody has been nominated yet. Then the HOH nominated you."
    assert "NOMINATION" in (ch._unbacked_outcome_absent(t, LIVE) or "")


# ORW-1211 review fixes: a guess word or a negation near a statement that the outcome HAPPENED does not exempt it.
REVIEW_CAUGHT = [
    ("Maybe she nominated you.", "NOMINATION"),
    ("Nobody expected it, you are evicted from the house.", "EVICTION"),
    ("Perhaps the player was evicted last night.", "EVICTION"),
    ("Probably she nominated you.", "NOMINATION"),
    ("I bet she nominated you already.", "NOMINATION"),
    ("No wonder she nominated you.", "NOMINATION"),
    ("Not gonna lie, she nominated you.", "NOMINATION"),
    ("Not gonna lie she nominated you.", "NOMINATION"),
    ("Who would have thought: you're on the block.", "NOMINATION"),
    ("Which of us is on the block, you are.", "NOMINATION"),
    ("Probably you're on the block.", "NOMINATION"),
    ("Maybe you've been nominated.", "NOMINATION"),
    ("Perhaps she put you on the block.", "NOMINATION"),
    ("Perhaps the nominee wins the veto, who knows? She wins the veto.", "VETO"),
    ("I wonder, she nominated you.", "NOMINATION"),
    ("Not surprisingly she nominated you.", "NOMINATION"),
    ("Who would've guessed, she nominated you.", "NOMINATION"),
    ("I wonder if you noticed, you've been nominated.", "NOMINATION"),
    ("She nominated you?", "NOMINATION"),
    ("Guess what? You're nominated.", "NOMINATION"),
    ("No doubt the HOH nominated you.", "NOMINATION"),
    ("Not that it matters, she nominated you.", "NOMINATION"),
    ("Maybe it was a joke, but you are the new HOH.", "HEAD OF HOUSEHOLD"),
    ("Probably the player was evicted from the house.", "EVICTION"),
    ("Nobody told me, but the nominee wins the veto.", "VETO"),
]
REVIEW_PASSED = [
    "Nobody's going to be nominated tonight.",
    "She won't put anyone on the block until the ceremony.",
    "Will she nominate you?",
    "Did she put me on the block?",
    "I bet the HOH nominates the quiet one.",
    "Whoever she nominates tomorrow will hate her.",
    "She will probably put me on the block.",
    "He might nominate you.",
    "You were not evicted.",
    "Nobody has put anyone on the block.",
    "Maybe she nominates both of us.",
    "Probably the HOH puts me on the block.",
    "I wonder who ends up on the block.",
    "I wonder if she nominates the player.",
    "Nobody here has won the veto.",
    "Is anyone on the block?",
]


@pytest.mark.parametrize("s,label", REVIEW_CAUGHT)
def test_review_a_guess_or_negation_beside_a_stated_outcome_is_still_caught(s, label):
    assert label in (ch._unbacked_outcome_absent(s, LIVE) or ""), s


@pytest.mark.parametrize("s", REVIEW_PASSED)
def test_review_open_or_negated_outcomes_still_pass(s):
    assert ch._unbacked_outcome_absent(s, LIVE) is None, s

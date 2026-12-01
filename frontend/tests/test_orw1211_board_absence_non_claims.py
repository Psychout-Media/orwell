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
    "I bet the player is evicted first.",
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

"""ORW-1277 (TC-1.3; ADR 0023 step 5 and its logging rule): when one sentence of a houseguest's speech is removed, the rest of their turn is not deleted with it.

The speaker-turn seam (`src/speaker_turns.py`) used to drop a whole turn whenever the sentence carrying its speaker tag was cut by any guard outside a short idiom list. A closed-fact claim
guard (a role claim, a board outcome, a count, a part of the day) says nothing about WHO may speak, so its cut re-heads the turn instead: the rest comes through byte for byte under the
speaker's tag. A guard that cut the SPEAKER (presence wall, knowledge wall, player voice) still takes the turn whole. Names and lines are synthetic; roles only."""
import importlib

import pytest

from src import guard_cuts
from src.speaker_turns import REHEAD_GUARDS, TAG_RE, TurnSeam, malformed

HEAD = '@[Ben Cole] — "Everyone knows Ava Ray holds the title."'
REST = ' He lowers his voice. "Keep it between us." He glances at the door.'
OTHER = "\n\n@[Cy Dunn] — \"Maybe.\" Cy shrugs.\n\nThe room goes quiet."
CLAIM_GUARDS = ["role-claim", "outcome-guard", "nominee-status", "met-everyone", "unbacked-morning", "clock-claim",
                "wrong-tally-sentence", "early-claim-sentence", "refusal", "recital", "inline-planning", "comp-repeat"]


def _feed(pre, post):
    seam = TurnSeam()
    return seam.feed(pre, post) + seam.finish(), seam


@pytest.mark.parametrize("guard", CLAIM_GUARDS)
def test_a_claim_guard_cutting_the_head_sentence_keeps_the_rest_of_the_turn_byte_for_byte(guard):
    assert guard in REHEAD_GUARDS
    pre = HEAD + REST + OTHER
    guard_cuts.record_cut(guard, HEAD, "u1277")
    post = pre.replace(HEAD, "", 1)  # the guard's own cut: exactly that one sentence
    out, seam = _feed(pre, post)
    assert out == "@[Ben Cole] " + REST.lstrip(" \t") + OTHER  # the rest of the turn and every other paragraph, untouched
    assert seam.dropped == 0 and malformed(out) == []


def test_a_cut_unit_of_several_sentences_is_known_by_each_of_its_sentences():
    unit = '@[Ben Cole] — "The nominees are set." "Ava Ray is Head of Household."'
    guard_cuts.record_cut("role-claim", unit, "u1277")
    for sentence in ('@[Ben Cole] — "The nominees are set." ', '"Ava Ray is Head of Household."'):
        assert guard_cuts.cut_by(sentence) == "role-claim"


def test_a_middle_sentence_removed_never_touches_its_neighbours():
    mid = ' "The board says otherwise."'
    pre = '@[Ben Cole] — "Morning."' + mid + ' He sits.\n\nNext.'
    guard_cuts.record_cut("clock-claim", mid.strip(), "u1277")
    out, seam = _feed(pre, pre.replace(mid, "", 1))
    assert out == '@[Ben Cole] — "Morning." He sits.\n\nNext.' and seam.dropped == 0


@pytest.mark.parametrize("guard", ["presence-wall", "knowledge-wall", "player-voice", "evicted-placement", "house-awake", "unbacked-sleep"])
def test_a_guard_that_cut_the_speaker_still_takes_the_turn_whole(guard):
    assert guard not in REHEAD_GUARDS
    pre = HEAD + REST + OTHER
    guard_cuts.record_cut(guard, HEAD, "u1277")
    out, _ = _feed(pre, pre.replace(HEAD, "", 1))
    assert "lowers his voice" not in out and "Ben Cole" not in out and "@[Cy Dunn]" in out and "The room goes quiet." in out


def test_the_cut_itself_is_still_on_the_ledger():
    guard_cuts.record_cut("role-claim", HEAD, "u1277-ledger")
    assert guard_cuts.cut_by(HEAD) == "role-claim"

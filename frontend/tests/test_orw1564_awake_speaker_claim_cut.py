"""ORW-1564 (dev rehearsal 2026-12-08: 12 speaker-turn-seam cuts, every one in a turn where the house-awake screen had cut a sentence first).

The seam is an amplifier: when a guard cuts the sentence that carries a turn's speaker tag, the rest of the turn goes with it unless the guard only cut a CLAIM. The house-awake screen cuts a
claim about the house (a morning greeting, light, "the house is up") before the 8am wake, but it also stands behind a SLEEPER speaking, so the seam could not tell the two and dropped the whole turn
either way. The screen now notes when the head it cuts is tagged with a houseguest the engine lists as awake (naming nobody it lists as asleep): that turn keeps its other sentences under a re-issued
tag. A sleeper, an unknown name, an untagged head or a status with no awake list still takes the turn whole. Roles only; the lines are synthetic."""
import asyncio

import pytest

from routes import chat_helpers as ch
from src import guard_cuts
from src.speaker_turns import TurnSeam, malformed

NIGHT = {"clockLabel": "5:30am, Day 3", "earlyMorning": True, "awake": ["Ana Role", "Cy Role"], "asleep": ["Sam Role"]}
REST = ' Ana rubs her eyes. "Keep your voice down." She glances at the stairs.'
OTHER = '\n\n@[Cy Role] — "Maybe." Cy shrugs.\n\nThe room goes quiet.'


CLAIM = '"Everyone is already awake in the kitchen."'
LIGHT = "Morning light fills the kitchen."


def head(name, claim=CLAIM):
    return f"@[{name}] — {claim}"


def screen(sentence, status=NIGHT):
    return asyncio.run(ch.screen_streamed_house_awake("u-1564a", sentence, status_in=dict(status), report=[]))


@pytest.fixture(autouse=True)
def _clean():
    guard_cuts.reset_for_tests()


def _shown(name, status=NIGHT, rest=REST, claim=CLAIM):
    """Run the real screen on the head, record the cut as the pre-emission guard does, and feed the seam the chunk as the guards left it."""
    h = head(name, claim)
    pre = h + rest + OTHER
    held = not screen(h, status)
    assert held, "the greeting is a house-awake claim and the engine clock is before the wake"
    guard_cuts.record_cut("house-awake", h, "u-1564a")
    seam = TurnSeam()
    return seam.feed(pre, pre.replace(h, "", 1)) + seam.finish()


def test_an_awake_houseguests_turn_keeps_its_other_sentences_after_a_claim_is_cut():
    out = _shown("Ana Role")
    assert out == "@[Ana Role] " + REST.lstrip(" \t") + OTHER  # the rest of the turn and every other paragraph, byte for byte
    assert malformed(out) == []


def test_a_morning_light_claim_cut_from_an_awake_houseguests_head_keeps_the_rest_of_the_turn_too():
    out = _shown("Ana Role", claim=LIGHT)
    assert out == "@[Ana Role] " + REST.lstrip(" \t") + OTHER


def test_a_sleepers_turn_still_goes_whole():
    out = _shown("Sam Role", rest=' Sam grins at you. "Sleep well."')
    assert "Sam" not in out and "Sleep well" not in out and "@[Cy Role]" in out and "The room goes quiet." in out


def _whole_turn_goes(head_sentence, status=NIGHT, rest=REST):
    """Run the real screen on the head, record the house-awake cut, feed the seam, and return what the player is shown."""
    pre = head_sentence + rest + OTHER
    assert not screen(head_sentence, status), "the claim is held"
    guard_cuts.record_cut("house-awake", head_sentence, "u-1564a")
    seam = TurnSeam()
    return seam.feed(pre, pre.replace(head_sentence, "", 1)) + seam.finish()


def _is_dropped_whole(out, speaker_word):
    return "rubs her eyes" not in out and "keep your voice down" not in out.lower() and speaker_word not in out and "@[Cy Role]" in out and "The room goes quiet." in out


@pytest.mark.parametrize("status", [{**NIGHT, "awake": []}, {k: v for k, v in NIGHT.items() if k != "awake"}], ids=["empty awake list", "no awake list"])
def test_without_an_awake_list_nobody_is_known_awake_and_the_turn_goes_whole(status):
    out = _whole_turn_goes(head("Ana Role"), status)
    assert _is_dropped_whole(out, "Ana Role")


@pytest.mark.parametrize("sentence", [head("Stranger Role"), head("Ana Impostor"), head("Ana Other"),
                                      '@[Ana Role] — "Everyone is already awake, Sam."'],
                         ids=["unknown name", "same first name, unlisted surname", "other surname", "a sleeper named in the sentence"])
def test_an_unknown_name_or_a_sleeper_named_in_the_sentence_takes_the_turn_whole(sentence):
    out = _whole_turn_goes(sentence)
    assert "rubs her eyes" not in out and "Keep your voice down" not in out and "@[Cy Role]" in out and "The room goes quiet." in out


def test_an_untagged_head_is_unchanged_and_notes_nothing():
    """An untagged head has no speaker to keep or drop: what follows is narration judged on its own (the seam's existing rule), and no awake decision is written."""
    h = "Everyone is already awake in the kitchen."
    out = _whole_turn_goes(h)
    assert not guard_cuts.awake_speaker(h)
    assert "rubs her eyes" in out and "@[Cy Role]" in out


def test_a_bare_first_name_only_one_houseguest_has_is_the_awake_one():
    out = _shown("Ana")
    assert out == "@[Ana] " + REST.lstrip(" \t") + OTHER


def test_a_first_name_two_houseguests_share_is_not_known_to_be_the_awake_one():
    status = {**NIGHT, "awake": ["Ana Role"], "asleep": ["Ana Other"]}
    out = _whole_turn_goes(head("Ana"), status)
    assert "rubs her eyes" not in out and "@[Cy Role]" in out


def test_a_later_hold_of_the_same_sentence_overwrites_the_earlier_decision():
    # Ana is awake at the first hold and asleep at the second: the second turn goes whole, however the first went
    first = _shown("Ana Role")
    assert "rubs her eyes" in first
    out = _whole_turn_goes(head("Ana Role"), {**NIGHT, "awake": ["Cy Role"], "asleep": ["Sam Role", "Ana Role"]})
    assert _is_dropped_whole(out, "Ana Role")


def test_a_cut_by_another_guard_forgets_an_earlier_awake_decision():
    h = head("Ana Role")
    screen(h)
    assert guard_cuts.awake_speaker(h)
    guard_cuts.record_cut("presence-wall", h, "u-1564a")
    assert not guard_cuts.awake_speaker(h)


def test_the_note_only_widens_the_house_awake_guard_not_the_others():
    h = head("Ana Role")
    guard_cuts.note_awake_speaker(h)
    guard_cuts.record_cut("presence-wall", h, "u-1564a")  # a guard that cut the SPEAKER still takes the turn whole
    pre = h + REST + OTHER
    seam = TurnSeam()
    out = seam.feed(pre, pre.replace(h, "", 1)) + seam.finish()
    assert "rubs her eyes" not in out and "@[Cy Role]" in out

"""ORW-1467: the real look fallbacks left after #3809. pronoun-mismatch and story-age were re-run over the cast-authoring replies recorded in
dev's llm-io.jsonl (no model calls); every hit was a false positive of the check, quoted here. The real cases still fail."""
import pytest

from src import orwell_cast_authoring as ca
from src.orwell_cast_authoring import pronoun_mismatch, story_age_conflict

MAN = {"id": "npc:1", "genderPresentation": "man", "age": 24, "name": "Teagan Cross"}
WOMAN = {"id": "npc:2", "genderPresentation": "woman", "age": 24, "name": "Abby Shah"}
SALMA = {"id": "npc:3", "name": "Salma Post", "genderPresentation": "woman", "age": 49}


def test_them_after_a_plural_body_part_is_that_thing_not_a_person():
    for line in ("Seated well forward on the edge of the bench, elbows braced on his knees, hands loose and empty between them, gaze fixed on "
                 "something past the lens, mouth at rest.",
                 "Front-and-center on the seat, knees wide, hands empty and loose on them, eyes straight into the camera, mouth at rest in a "
                 "serious, unsmiling line."):
        assert not ca.pronoun_mismatch(line, "man"), line
    assert ca.pronoun_mismatch("Arms folded, daring them to look away.", "man")  # "them" with no plural thing before it: other people
    assert ca.pronoun_mismatch("Their arms are folded.", "man")
    assert ca.pronoun_mismatch("Hands on his knees, smiling at them all.", "woman")  # "his" still contradicts a woman


def test_at_an_age_below_the_card_age_after_a_past_verb_is_a_life_event():
    assert not ca.story_age_conflict("Teagan Cross was born in Cabo Verde and came to the US at 22, landing in Sunnyvale with two duffel bags.", MAN)
    assert not ca.story_age_conflict("Abby Shah was born in India and landed in Queens at 22, moving straight into the family business.", WOMAN)
    assert ca.story_age_conflict("At 47 she is the oldest in the house.", SALMA)
    assert ca.story_age_conflict("Now, at 22, she runs the shop.", WOMAN)
    assert ca.story_age_conflict("She moved to Austin at 26, and loves it.", WOMAN)  # older than the card: never a past event


# ── the second pass (the checks re-read over fixed sentences; no model calls) ──
AGE_NPC = {"age": 24, "genderPresentation": "man", "name": "Test Person"}


@pytest.mark.parametrize("text", [
    "Two years ago, at 22, he quit school.",
    "Fresh out of school at 22, he started over.",
    "He opened a bakery at 22 with his brother.",
])
def test_an_at_age_that_dates_a_past_event_is_not_a_stated_age(text):
    assert story_age_conflict(text, AGE_NPC) is False


@pytest.mark.parametrize("text", [
    "He is 22 years old and works nights.",
    "At 22 he is the youngest in the house.",
    "Now at 22, he runs the place.",
])
def test_a_present_tense_wrong_age_is_still_caught(text):
    assert story_age_conflict(text, AGE_NPC) is True


@pytest.mark.parametrize("text", [
    "Laces untied, trousers rolled, a chain looped over them",
    "Ankles crossed, hands resting on them.",
    "Forearms bare, rings on them.",
])
def test_them_after_a_preposition_and_a_plural_body_part_or_garment_names_the_thing(text):
    assert pronoun_mismatch(text, "man") is False


def test_them_that_names_people_is_still_a_mismatch_for_a_man():
    assert pronoun_mismatch("Daring them to look.", "man") is True
    assert pronoun_mismatch("Standing with them in the kitchen.", "man") is True

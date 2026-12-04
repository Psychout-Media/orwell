"""ORW-1467: the real look fallbacks left after #3809. pronoun-mismatch and story-age were re-run over the cast-authoring replies recorded in
dev's llm-io.jsonl (no model calls); every hit was a false positive of the check, quoted here. The real cases still fail."""
from src import orwell_cast_authoring as ca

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

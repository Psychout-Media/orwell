"""ORW-1469 (follow-up): the floor prompt carries the card's onCamera line once; a brief's writer already reads it. Card shape from the prod report, invented values."""
import importlib

B = importlib.import_module("src.orwell_photo_brief")

CARD = {"name": "Role A", "physicalCharacteristics": {"onCamera": "Role A looks past the lens, half-smiling, as if mid-story."}}
FLOOR = "An ordinary person, not a model. Setting: a kitchen. Light: soft morning. The moment: a calm look."


def test_the_floor_path_carries_the_on_camera_line_without_the_name():
    out = B.final_prompt(FLOOR, None, None, CARD)
    assert "half-smiling" in out and "Role A" not in out
    assert out.index("On camera") < out.index("Light:")


def test_a_prompt_that_already_says_it_gets_it_once():
    once = B.final_prompt(FLOOR, None, None, CARD)
    assert B.final_prompt(once, None, None, CARD).count("half-smiling") == 1


def test_a_card_without_the_line_is_untouched():
    card = {"name": "Role B", "physicalCharacteristics": {}}
    assert B.final_prompt(FLOOR, None, None, card) == B._insert_presentation(FLOOR, B.presentation_sentence(card))


def test_a_brief_is_left_to_its_writer():
    brief = {"where": "a kitchen", "doing": "pausing", "wear": "a green hoodie", "timeLight": "soft morning", "expressionBody": "a calm look", "inFrame": ["a mug", "a plant"], "why": "w", "tie": "t"}
    assert "On camera" not in B.final_prompt(FLOOR, brief, {}, CARD)

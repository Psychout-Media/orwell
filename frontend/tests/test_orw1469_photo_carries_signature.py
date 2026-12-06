"""ORW-1469: the photo must carry the card's lookSignature. The engine's floor prompt never prints it (only a brief does), so a person without a brief, or a brief whose signature was repaired away, was shot without the
thing the card claims. Card shape from the prod report (invented values; the beanie / dark-brown side part case)."""
import importlib

B = importlib.import_module("src.orwell_photo_brief")

CARD = {"name": "Role A", "genderPresentation": "nonbinary", "physicalCharacteristics": {"lookSignature": "A plain black beanie pulled down over a neat dark-brown side part", "hair": "short dark-brown side part"}}
FLOOR = "An ordinary person, not a model. Hair: short dark-brown side part. Wearing a green zip-up hoodie, in their own everyday clothes. Setting: a kitchen. Light: soft morning. The moment: a calm look."


def test_the_floor_path_carries_the_cards_signature():
    out = B.final_prompt(FLOOR, None, None, CARD)
    assert "A plain black beanie pulled down over a neat dark-brown side part" in out
    assert out.index("memorable detail") < out.index("Light:")


def test_a_prompt_that_already_says_it_gets_it_once():
    once = B.final_prompt(FLOOR, None, None, CARD)
    assert B.final_prompt(once, None, None, CARD).count("beanie") == 1


def test_a_card_without_a_signature_is_untouched():
    card = {"name": "Role B", "physicalCharacteristics": {}}
    assert B.final_prompt(FLOOR, None, None, card) == B._insert_presentation(FLOOR, B.presentation_sentence(card))


def test_a_brief_that_lost_its_signature_gets_it_back():
    brief = {"where": "a kitchen", "doing": "pausing", "wear": "a green zip-up hoodie", "timeLight": "soft morning", "expressionBody": "a calm look", "inFrame": ["a mug", "a plant"], "why": "w", "tie": "t"}
    out = B.final_prompt(FLOOR, brief, {}, CARD)
    assert "beanie" in out

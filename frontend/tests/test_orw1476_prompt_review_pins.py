"""ORW-1476 (acceptance 3): the written review of the casting system prompts found rules that cannot both be followed; each is fixed in the text and pinned here so the pair cannot return.

1. The signature rule said "the wardrobe carries it" while its own examples (nails, facial hair, glasses, a hairstyle) are not garments. The card carries it (wardrobe, photoHair or the look fields).
2. The signature rule allowed glasses or jewellery while the card-writer prompt says the dealt distinguishingMark lives in distinguishingMark ONLY and is never repeated in another field. The mark wins.
3. The photo sheet said clothes should make the person read as their casting type at a glance, while the card writer says style and clothes start from the person's own life. The person's own life wins.
Invented text only."""
import importlib

R = importlib.import_module("src.orwell_cast_rules")
A = importlib.import_module("src.orwell_cast_authoring")


def test_the_signature_is_carried_by_the_card_not_only_the_garments():
    s = R.SENTENCES["signature"]
    assert "the wardrobe carries it" not in s
    assert "the card carries it" in s and "photoHair" in s


def test_the_signature_is_never_the_dealt_mark():
    s = R.SENTENCES["signature"]
    assert "different thing from the card's distinguishingMark" in s
    assert "lives only in distinguishingMark" in s


def test_the_casting_type_read_is_bounded_by_the_persons_own_life():
    for text in (A.PHOTO_SHEET_RULES, A.PHOTO_SHEET_SYSTEM, A._SYSTEM):
        assert "the person's own life wins over the type" in text

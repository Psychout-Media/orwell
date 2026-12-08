"""ORW-1389 (Kevin 12-04, measured on dev): the look checks failed real, ordinary pieces, the strict retry could not see why, and the card
fell back to the seeded brief. Each case is a value a dev cast actually wrote. The real failures (two garments in one piece, words on
the clothes, a brand) still fail."""
from src import orwell_cast_authoring as CA
from src import orwell_cast_realism as RL

_NPC = {"id": "npc:1", "age": 30, "presentation": "western ranch",
        "physicalCharacteristics": {"hair": "short brown hair", "heightBuild": "tall and lean"}}


def _codes(**pc):
    base = {"hair": "short brown hair", "heightBuild": "tall and lean", "style": "plain everyday clothes"}
    base.update(pc)
    return CA.look_problems({"physicalCharacteristics": base}, _NPC)


def test_off_white_is_a_colour_not_the_brand():
    assert "wardrobe-shape" not in _codes(wardrobe=["grey zip-up hoodie", "baggy light-wash jeans", "off-white canvas sneakers"])
    assert "wardrobe-shape" in _codes(wardrobe=["grey zip-up hoodie", "baggy light-wash jeans", "Off-White sneakers"])


def test_a_negated_logo_is_not_text_on_the_clothes():
    assert "wardrobe-shape" not in _codes(wardrobe=["tan canvas chore jacket", "white tee, logo-free", "jeans with no lettering"])
    assert "wardrobe-shape" in _codes(wardrobe=["tan canvas chore jacket", "white tee with a small logo", "worn jeans"])


def test_ropers_and_an_anorak_are_garments():
    assert RL.is_garment("worn brown leather ropers") and RL.is_garment("navy zip anorak with a plain hood")
    assert "wardrobe-not-garment" not in _codes(wardrobe=["a deep green snap-button work shirt", "slim dark-wash jeans", "worn brown leather ropers"])
    assert not RL.is_garment("a confident swagger")


def test_a_material_word_before_a_garment_or_a_part_is_one_garment():
    assert not RL.is_multi_garment("black zip-up work jacket with a fleece collar")
    assert not RL.is_multi_garment("a snug knit beanie worn indoors and out")
    assert RL.is_multi_garment("grey zip-up hoodie over a plain white tee")
    assert RL.is_multi_garment("a knit sweater vest, always buttoned, over whatever shirt the day allows")
    assert RL.is_multi_garment("a vest over a polo")


def test_a_hand_dyed_scarf_is_not_a_hair_signature():
    assert RL.tag_card({"physicalCharacteristics": {"lookSignature": "A hand-dyed indigo cotton scarf knotted loosely at the neck"}})["signature"] != ["hair"]
    assert "signature-hair" not in _codes(lookSignature="A hand-dyed indigo cotton scarf knotted loosely at the neck",
                                          hair="shoulder-length brown, straight, soft")


def test_combed_straight_back_is_a_direction_not_a_texture():
    assert RL.hair_signature_conflict("Salt-and-pepper hair combed straight back off the brow",
                                      "thick and unruly salt-and-pepper, cut short on the sides") == []
    assert RL.hair_signature_conflict("long straight hair", "tight curls") == ["straight"]
    assert RL.hair_signature_conflict("A short natural dark afro", "close-cropped, dark brown hair") == ["afro"]


def test_the_prompt_tells_the_writer_how_to_fit_a_layered_outfit_and_not_to_negate_logos():
    from src import orwell_cast_rules as R
    assert "list the outer layer" in R.SENTENCES["wardrobe-pieces"]
    assert "never write that it has no logo" in R.SENTENCES["wardrobe-shape"]
    assert "names no second garment" in R.SENTENCES["signature"]


def test_a_single_earring_and_a_lapel_pin_are_accessories():
    assert "wardrobe-not-garment" not in _codes(wardrobe=["cream ribbed long-sleeve top", "wide-leg black trousers", "silver hoop earring"])
    assert RL.is_garment("gold wing pin on the collar")

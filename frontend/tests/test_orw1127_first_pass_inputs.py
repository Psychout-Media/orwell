"""ORW-1127 (the build part): the first-pass look-check failures came from what the cast writer was HANDED, not from the check. Every example the writer is given must
pass the check's own word lists:
- the engine's dealt style accents (one went in as "a loop of keys on a lanyard": a banned work badge);
- every style family's sample (the punk sample named "safety pins": banned);
- the dealt signature kind (a dealt hat, jacket, top, trousers or shoes the 2-3 wardrobe pieces left out failed as signature-not-worn).
The rule text tells the writer the signature is the thing itself, no clause (a habit clause tripped the printed-words net and the 90-character cap).
Roles only; no model call."""
import importlib
import pathlib
import re

R = importlib.import_module("src.orwell_cast_realism")
SF = importlib.import_module("src.orwell_style_families")
RULES = importlib.import_module("src.orwell_cast_rules")
REPO = pathlib.Path(__file__).resolve().parents[2]


def _ts_list(path, name):
    src = (REPO / path).read_text(encoding="utf-8")
    m = re.search(r"export const " + name + r": readonly string\[\] = \[(.*?)\];", src, re.S)
    assert m, name
    return re.findall(r'"([^"]+)"', m.group(1))


def test_no_dealt_style_accent_is_a_garment_the_check_bans():
    accents = _ts_list("src/engine/lookVariants.ts", "STYLE_ACCENTS")
    assert len(accents) >= 10
    assert [a for a in accents if R.unreal_clothes(a)] == []


def test_no_style_family_sample_carries_a_word_the_check_bans():
    fams = SF.STYLE_FAMILIES
    assert [f["id"] for f in fams if R.unreal_clothes(f["sample"])] == []
    punk = next(f for f in fams if f["id"] == "punk")
    assert SF.families_mentioned(punk["sample"]) == ["punk"]   # the sample still reads as its own family, and as no other


def test_the_engine_and_front_end_family_samples_agree():
    src = (REPO / "src/domain/styleFamilies.ts").read_text(encoding="utf-8")
    fams = SF.STYLE_FAMILIES
    for f in fams:
        assert f'sample: "{f["sample"]}"' in src, f["id"]


def test_a_dealt_garment_signature_tells_the_writer_the_wardrobe_carries_it():
    for kind in R.signature_categories():
        line = R.render_stance({"signature": kind})
        assert ("that garment is one of the wardrobe pieces" in line) == (kind in R.WORN_SIGNATURE_KINDS), kind
        assert ("not one of the 2-3 wardrobe pieces" in line) == (kind in R.LOOK_SIGNATURE_KINDS), kind   # a dealt jewellery signature was written as a 4th piece
    assert not set(R.WORN_SIGNATURE_KINDS) & set(R.LOOK_SIGNATURE_KINDS)
    # every kind flagged as worn names a garment group the unworn check reads, and the unworn groups are all covered by a flagged kind
    for kind in R.WORN_SIGNATURE_KINDS:
        assert kind in R.signature_categories()
        assert R.signature_unworn(R.plain_label("signature", kind), ["a plain white tee"]) or kind == "top", kind


def test_the_signature_rule_asks_for_the_thing_itself_and_the_garment_in_the_wardrobe():
    txt = RULES.SENTENCES["signature"]
    assert "with no clause about when, why or how they wear or touch it" in txt
    assert "that same garment is one of the wardrobe pieces" in txt


def test_the_on_camera_budget_counts_the_closing_read_and_a_layered_piece_is_named_as_two():
    wr = "".join(str(v) for v in RULES.SENTENCES.values())
    assert "characters in all, a closing read included" in wr   # a 245-character moment with its read failed oncamera-scene
    assert 'a work jacket with a flannel under it' in wr            # a jacket written with the shirt under it failed wardrobe-multi and wardrobe-shape


# ---- the bandana (Coordinator 12-21: a check bug; a bandana is a scarf as much as headwear) ----
WARDROBE = ["olive canvas jacket", "dark straight-leg jeans", "brown leather boots"]


def test_a_bandana_on_the_head_the_neck_or_a_wrist_counts_as_worn():
    for sig in ("a red bandana tied over her curls", "a faded blue bandana knotted at the neck", "a plaid bandana tied around her wrist"):
        assert R.signature_unworn(sig, WARDROBE) == [], sig


def test_a_dealt_shoes_or_top_signature_the_wardrobe_lacks_still_fails():
    assert R.signature_unworn("bright red high-top sneakers", ["olive canvas jacket", "dark straight-leg jeans"]) == ["shoes"]
    assert R.signature_unworn("a faded striped tee", ["dark straight-leg jeans", "brown leather boots"]) == ["top"]
    assert R.signature_unworn("a bandana and bright red sneakers", ["olive canvas jacket", "dark straight-leg jeans"]) == ["shoes"]   # the bandana is excused, the sneakers are not

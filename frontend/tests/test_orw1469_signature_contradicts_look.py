"""ORW-1469 (Kevin's playtest 2026-12-04, npc:2): after the fit audit rewrote the wardrobe, the card kept hair "shoulder-length salt-and-pepper
hair tucked behind the ears" with lookSignature "A plain black beanie pulled down over a neat dark-brown side part" (wrong hair colour, and no
beanie in the wardrobe). The whole look is checked again after a rewrite; a contradicting signature fails and is rewritten."""
import json

from conftest import _run  # noqa: E402
from src import orwell_cast_authoring as ca
from src import orwell_cast_realism as RL

HAIR = "shoulder-length salt-and-pepper hair tucked behind the ears"
SIG = "A plain black beanie pulled down over a neat dark-brown side part"


def _pc(**kw):
    pc = {"heightBuild": "average height, lean", "skinTone": "fair", "hair": HAIR, "photoHair": HAIR, "facialFeatures": "a narrow face",
          "distinguishingMark": "none notable", "ageLook": "mid-forties", "style": "plain dark everyday clothes",
          "wardrobe": ["charcoal crewneck sweater", "dark straight-leg jeans", "black leather boots"],
          "onCamera": "hands in pockets, eyes past the lens, a thoughtful look.", "lookSignature": SIG}
    pc.update(kw)
    return pc


_NPC = {"id": "npc:2", "age": 45, "presentation": "everyday casual", "genderPresentation": "nonbinary"}


def test_the_playtest_look_fails_the_whole_look_check():
    assert "signature-hair" in ca.look_problems({"physicalCharacteristics": _pc()}, _NPC)


def test_a_signature_hair_colour_must_match_the_hair_lines():
    assert RL.hair_colour_conflict(SIG, HAIR) == ["dark-brown"]
    assert RL.hair_colour_conflict("a silver ponytail kept neat", HAIR) == []
    assert RL.hair_colour_conflict("A plain black beanie pulled low", HAIR) == []  # black is the beanie, not the hair
    assert RL.hair_colour_conflict("a dark ponytail", "long brown hair") == []


def test_a_signature_garment_must_be_in_the_wardrobe():
    sig = "A plain black beanie pulled low over the ears"
    assert RL.signature_unworn(sig, ["charcoal crewneck sweater", "dark jeans", "black boots"]) == ["hat"]
    assert RL.signature_unworn(sig, ["charcoal crewneck sweater", "dark jeans", "black beanie"]) == []
    assert RL.signature_unworn("a thin silver chain necklace", ["grey tee", "jeans"]) == []  # jewellery may sit outside the pieces
    assert "signature-not-worn" in ca.look_problems({"physicalCharacteristics": _pc(lookSignature=sig)}, _NPC)
    assert "signature-not-worn" not in ca.look_problems(
        {"physicalCharacteristics": _pc(lookSignature=sig, wardrobe=["charcoal crewneck sweater", "dark jeans", "black beanie"])}, _NPC)


def test_the_fit_audit_rewrites_a_signature_its_new_wardrobe_contradicts():
    cards = [{**_NPC, "vocation": "office manager", "physicalCharacteristics": _pc()},
             {"id": "npc:9", "age": 30, "presentation": "everyday casual", "vocation": "office manager",
              "physicalCharacteristics": _pc(hair="short dark hair", photoHair="short dark hair", lookSignature="thin silver hoop earrings")}]
    replies = [json.dumps({"misfits": [{"id": "npc:2", "piece": "black leather boots", "why": "too formal for the job"}]}),
               json.dumps({"wardrobe": ["charcoal crewneck sweater", "dark straight-leg jeans", "grey canvas sneakers"]}),  # no signature: the old one stays
               json.dumps({"lookSignature": "a thin silver chain necklace worn every day"})]
    asks, writes = [], {}

    async def llm_fn(messages):
        asks.append(messages[-1]["content"] if messages else "")
        return replies.pop(0) if replies else json.dumps({"misfits": []})

    async def write_look_fn(hid, new):
        writes[hid] = new
        return {"accepted": True}

    _run(ca.fit_audit_pass(cards, llm_fn, write_look_fn))
    assert any("The lookSignature fails" in a and "grey canvas sneakers" in a for a in asks), asks
    assert writes["npc:2"]["lookSignature"] == "a thin silver chain necklace worn every day"
    assert writes["npc:2"]["wardrobe"][2] == "grey canvas sneakers"
    final = {**cards[0]["physicalCharacteristics"], **writes["npc:2"]}
    assert not [c for c in ca.look_problems({"physicalCharacteristics": final}, _NPC) if c.startswith("signature-")]

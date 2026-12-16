"""ORW-431: the 40-seed stale-writer test. A writer that ALWAYS hands back stale text (another given name, the other pronoun, a wrong age, the show's own name) must never get an inconsistent story onto a card: for each of 40
seeded casts of fifteen, whatever the authoring pass commits reads clean against the card's own pinned facts (`card_consistency`), and no committed text carries the stale name, pronoun or age. This tests the pipeline's order
(the card's facts decide what is committed), not a list of contradiction classes. No model call; invented people, roles only."""
import json
import random
import re

import pytest

from conftest import _run

from src import orwell_cast_authoring as ca

GIVEN = ["Ava", "Bo", "Cal", "Dee", "Eli", "Fay", "Gus", "Hal", "Ivy", "Jon", "Kai", "Lou", "Max", "Ned", "Oli", "Pam", "Quin", "Rae", "Sol", "Tia"]
STALE_GIVEN = "Zeke"
GENDERS = ["man", "woman", "nonbinary"]
PRON = {"man": ("he", "his"), "woman": ("she", "her"), "nonbinary": ("they", "their")}
OTHER = {"man": ("she", "her"), "woman": ("he", "his"), "nonbinary": ("he", "his")}


def _cast(seed: int) -> list:
    rng = random.Random(seed)
    out = []
    for i in range(15):
        g = rng.choice(GENDERS)
        out.append({"id": f"npc:{i + 1}", "name": f"{GIVEN[(i + seed) % len(GIVEN)]} Surname{i}", "genderPresentation": g, "age": rng.randint(21, 58),
                    "hometown": "Springfield, Ohio", "vocation": "teacher"})
    return out


def _stale_text(npc: dict) -> str:
    sub, pos = OTHER[npc["genderPresentation"]]
    wrong_age = npc["age"] + 17
    return (f"{STALE_GIVEN} grew up near the lake. {sub.capitalize()} is {wrong_age} and {pos} laugh fills the Big Brother house; "
            f"{sub} keeps {pos} circle small and loyal, and {sub} reads a room before speaking.")


def _llm_for(cast):
    by_name = {}

    async def _llm(messages):
        blob = json.dumps(messages)
        npc = next((c for c in cast if f'"{c["id"]}"' in blob or c["name"] in blob), cast[0])
        t = _stale_text(npc)
        return json.dumps({"biography": t, "identityConcept": t, "physicalCharacteristics": {
            "heightBuild": "average build", "skinTone": "fair", "hair": "brown", "facialFeatures": "an open face",
            "distinguishingMark": "none notable", "ageLook": "late twenties", "style": "plain"}})
    return _llm


@pytest.mark.parametrize("seed", range(40))
def test_a_writer_that_always_returns_stale_text_never_puts_an_inconsistent_story_on_a_card(seed):
    cast = _cast(seed)
    written: list = []

    async def _write(profile):
        written.append(profile)
        return {"accepted": True}

    _run(ca.author_cast([dict(c) for c in cast], _llm_for(cast), _write, user=f"probe-431-{seed}"))
    by_id = {c["id"]: c for c in cast}
    for p in written:
        npc = by_id.get(p.get("id") or p.get("houseguestId") or p.get("hid"))
        assert npc is not None, f"seed {seed}: a write for an unknown houseguest"
        for field in ("biography", "identityConcept"):
            text = p.get(field)
            if not isinstance(text, str):
                continue
            assert STALE_GIVEN not in text, f"seed {seed}: the stale given name reached a card"
            assert "Big Brother" not in text, f"seed {seed}: the show's name reached a card"
            assert not ca.story_age_conflict(text, npc), f"seed {seed}: a wrong age reached a card"
            assert not ca.pronoun_conflict_sentences(text, npc), f"seed {seed}: the other pronoun reached a card"
        # the whole card reads clean against its own pinned facts (the look fields are not this test's subject)
        codes = [c for c in ca.card_consistency(p, npc, cast) if not c.startswith("look-missing-")]
        assert codes == [], f"seed {seed}: {codes}"


def test_the_writer_stub_really_is_stale_for_every_card():
    """Guard the guard: the stub's text is wrong on every axis the gate reads, so a green run above is the gate working."""
    for npc in _cast(0):
        t = _stale_text(npc)
        assert ca.story_age_conflict(t, npc)
        assert STALE_GIVEN in t and "Big Brother" in t


@pytest.mark.parametrize("text,wrong", [("They are 75 and loud.", True), ("She turned 40 in the house.", True), ("Gus, 75, is loud.", True),
                                         ("The house is 30 feet wide.", False), ("They are 20 minutes late.", False),
                                         ("He is 58 and loud.", False), ("Dana, 61, runs the bar.", False)])
def test_the_plain_age_forms_the_stale_writer_got_through_are_read(text, wrong):
    npc = {"id": "npc:1", "name": "Gus Surname", "genderPresentation": "nonbinary", "age": 58}
    assert ca.story_age_conflict(text, npc) is wrong

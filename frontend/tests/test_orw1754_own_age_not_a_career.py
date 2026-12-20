"""ORW-1754 - the identity lint must not read a houseguest's OWN pinned age (30-34) as a multi-decade career.

Live run: a 34-year-old woman's authored biography was dropped by the lint on every attempt (it states her age as "34-year-old", which
`_LONG_CAREER` reads as a career span), so the house-entry gate waited out the backfill cadence. Roles and synthetic text only.
"""
import pytest
from src.orwell_cast_authoring import coherence_conflicts

TAIL = " She runs a small shop and keeps her opinions to herself. She is quietly competitive."


@pytest.mark.parametrize("age,phrase", [
    (34, "A 34-year-old shop owner from a small town."),
    (31, "At 31 years old, a shop owner from a small town."),
    (30, "A thirty-year-old shop owner from a small town."),
    (33, "A 33 years old shop owner from a small town."),
])
def test_own_pinned_age_is_not_a_career(age, phrase):
    npc = {"age": age, "genderPresentation": "woman", "vocation": "shop owner"}
    assert coherence_conflicts({"biography": phrase + TAIL}, npc) == []


def test_a_real_career_span_is_still_dropped():
    npc = {"age": 34, "genderPresentation": "woman", "vocation": "shop owner"}
    assert coherence_conflicts({"biography": "A 34-year-old who has run the shop for thirty years." + TAIL}, npc) == ["biography"]
    assert coherence_conflicts({"biography": "A 34-year-old with 40 years of experience." + TAIL}, npc) == ["biography"]


def test_a_different_age_number_is_still_dropped():
    npc = {"age": 34, "genderPresentation": "woman", "vocation": "shop owner"}
    assert coherence_conflicts({"biography": "A 33-year-old shop owner." + TAIL}, npc) == ["biography"]

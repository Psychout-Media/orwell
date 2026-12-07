"""ORW-1512: the presence wall read "<Name>'s <place> <verb>" as the person staged in the scene ("where Bo Lane's HOH room stands open" put an absent Bo Lane in the
player's room, so a one-check rewrite that voiced the HOH room was refused). A possessive naming a PLACE or a piece of furniture that is theirs (room, suite, bed, chair, door...)
is not the person; a real presence claim ("Bo Lane leans on the counter", "Bo's leaning", "Bo Lane, by the door", "Bo Lane's head turns") still is. Invented names only."""
import asyncio

import pytest

import src.agent_tools  # noqa: F401  (import order, as the other one-check tests)
from test_a2_presence_wall import _house, _state
from routes import chat_helpers as ch

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off")]

ANA, BO = "Ana Reed", "Bo Lane"
STATE = dict(_state("living-room", present=[ANA], house=_house(active=[ANA, BO])), beatSeq=3)


def _flagged(text: str) -> list:
    seen: list = []
    asyncio.run(ch.screen_presence_wall("o1512", text, state=STATE, report=seen))
    return [who for _, _, who, _ in seen]


@pytest.mark.parametrize("text", [
    f"{ANA} glances up the stairs, where {BO}'s HOH room stands open to the house.",
    f"{ANA} glances up the stairs, where Bo's room stands open.",
    f"{BO}'s suite sits empty at the top of the stairs.",
    f"{BO}'s bed stays made, the blanket squared at the corners.",
    f"{BO}'s chair stands empty at the end of the table.",
    f"{BO}'s door stays shut all afternoon.",
    f"{BO}'s empty HOH room waits at the top of the stairs.",
])
def test_a_possessive_place_or_furniture_does_not_put_the_person_in_the_room(text):
    assert _flagged(text) == []


@pytest.mark.parametrize("text", [
    f"{BO} leans on the counter beside you.",
    f"Bo's leaning on the counter beside you.",
    f"{BO}, by the door, folds his arms.",
    "Bo's been leaning on the counter all night.",
    f"{BO}'s head turns toward you.",
    f"{BO}'s grin widens as he sits beside you.",
    f"{BO} sits on his bed beside you.",
    f"{BO}'s room key in hand, {BO} leans on the counter.",
    "Bo's sitting in his chair beside you.",
    "Bo's leaning against the door.",  # the place mask takes only the possessive span: the same name staged later is still caught
])
def test_a_real_presence_claim_is_still_caught(text):
    assert _flagged(text) == [BO]


@pytest.mark.parametrize("text", [
    "Bo's at the door, arms folded.",       # "Bo's" = "Bo is": a contraction placement, never a possessive place
    "Bo's by his bed, waiting for you.",
    "Bo's sitting in his chair beside you.",
    "Bo's leaning against the door.",
    "Bo's just in the doorway.",
])
def test_the_place_mask_never_takes_a_contraction(text):
    """The mask removes only "<Name>'s [adjective/noun] <place>": a preposition, article, pronoun or verb form after "'s" means "is", so the span is left for the presence matchers."""
    assert ch._mask_owned_places(text, "Bo") == text


@pytest.mark.parametrize("text,masked", [
    ("where Bo's HOH room stands open", "where   stands open"),
    ("Bo's empty HOH room waits", "  waits"),
    ("Bo's chair sits empty", "  sits empty"),
])
def test_the_place_mask_takes_the_possessive_place_span(text, masked):
    assert ch._mask_owned_places(text, "Bo") == masked


@pytest.mark.usefixtures("converted_rules_promoted")
def test_the_original_case_a_rewrite_naming_the_absent_hohs_room_is_shown(monkeypatch):
    """The real loop (stubbed narrator and rewrite): a draft that stages absent Bo Lane is rewritten; the rewrite names only his ROOM, so it is shown (before ORW-1512 the presence
    check refused it and the player got the plain line)."""
    from test_one_check_wired import _on, _run, _rw
    from test_orw1235_whole_reply import _PHANTOM
    from src import one_check
    one_check.reset_registry()
    try:
        _on(monkeypatch)
        fixed = f"{ANA} glances up the stairs, where {BO}'s HOH room stands open to the house."
        calls = _rw(monkeypatch, fixed)
        shown, _s, _e = _run(monkeypatch, [{"deltas": ["The kitchen is quiet. ", _PHANTOM]}], state=STATE, owner="o1512-loop")
        assert len(calls) == 1 and shown.strip() == fixed
    finally:
        one_check.reset_registry()

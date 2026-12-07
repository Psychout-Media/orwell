"""ORW-1286 (TC-2.9) acceptance 2, through the REAL game-turn loop with a stub narrator: the world block hands over a departure, the narrator's draft leaves it out, and the one
check rewrites the reply once with the specific correction; the shown reply voices the exit. A rewrite that still leaves it out is shown as it is (an omission alone never turns
the reply into the plain line), and a draft that voices the exit is released with no rewrite. Stubbed model and engine, invented names only. The rule itself is ORW-1285 S10
(`src/one_check_rules/must_voice.py`); this file pins it end to end."""
import pytest

from test_a2_presence_wall import _house, _state
from test_one_check_wired import _clean, _on, _run, _rw  # noqa: F401  (the registry reset fixture rides along)

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off"), pytest.mark.usefixtures("converted_rules_promoted")]

ANA, BO = "Ana Reed", "Bo Lane"
BOARD = dict(_state("living-room", present=[ANA], house=_house(active=[ANA, BO])), beatSeq=3)  # Bo has just left the player's room
DRAFT = "The kitchen is quiet. Ana Reed sets the kettle on. "
VOICED = "Bo Lane pushes back his chair and heads out to the yard. Ana Reed sets the kettle on."


@pytest.fixture(autouse=True)
def _departure(monkeypatch):
    from src import world_first_turn as wft
    items = [{"name": BO, "kind": "departure"}]
    monkeypatch.setattr(wft, "must_voice_items", lambda owner: [dict(i) for i in items])
    monkeypatch.setattr(wft, "must_voice_names", lambda owner: (set(), {BO}))
    yield


def test_a_draft_that_leaves_out_a_departure_is_rewritten_once_and_the_shown_reply_voices_it(monkeypatch):
    _on(monkeypatch)
    calls = _rw(monkeypatch, VOICED)
    shown, _stored, _extra = _run(monkeypatch, [{"deltas": [DRAFT]}], state=BOARD, owner="o1286a")
    assert len(calls) == 1, "rewritten exactly once"
    note = calls[0][-1]["content"]
    assert calls[0][-1]["role"] == "user" and BO in note, "the correction names the houseguest whose exit was left out"
    assert shown.strip() == VOICED
    assert "heads out" in shown and BO in shown


def test_a_rewrite_that_still_leaves_it_out_is_shown_never_the_plain_line(monkeypatch):
    _on(monkeypatch)
    still = "Ana Reed sets the kettle on and hums."
    calls = _rw(monkeypatch, still)
    shown, _stored, _extra = _run(monkeypatch, [{"deltas": [DRAFT]}], state=BOARD, owner="o1286b")
    assert len(calls) == 1, "once: a second miss is counted on the re-check, never a second rewrite"
    assert shown.strip() == still


def test_a_draft_that_voices_the_departure_is_released_with_no_rewrite(monkeypatch):
    _on(monkeypatch)
    calls = _rw(monkeypatch, "UNUSED")
    shown, _stored, _extra = _run(monkeypatch, [{"deltas": [VOICED]}], state=BOARD, owner="o1286c")
    assert calls == [] and shown.strip() == VOICED


def test_a_group_leaving_together_is_voiced_by_naming_one_of_them(monkeypatch):
    """The card's roll-call risk: a group that leaves together counts as voiced when the reply shows any one of them going."""
    from src import world_first_turn as wft
    cy = "Cy Moss"
    group = [{"name": BO, "kind": "departure", "groupId": "g1"}, {"name": cy, "kind": "departure", "groupId": "g1"}]
    monkeypatch.setattr(wft, "must_voice_items", lambda owner: [dict(i) for i in group])
    monkeypatch.setattr(wft, "must_voice_names", lambda owner: (set(), {BO, cy}))
    _on(monkeypatch)
    calls = _rw(monkeypatch, "UNUSED")
    board = dict(_state("living-room", present=[ANA], house=_house(active=[ANA, BO, cy])), beatSeq=3)
    shown, _stored, _extra = _run(monkeypatch, [{"deltas": [VOICED]}], state=board, owner="o1286d")
    assert calls == [] and shown.strip() == VOICED

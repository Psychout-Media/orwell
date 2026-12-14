"""ORW-1288 (TC-2.11) criterion 2: a stub reply that walks a houseguest into the player's room when nobody called for it is written again by the one check; the engine's presence is unchanged
(the front end issues no move for it). Driven through the real `stream_agent_loop` with a stub narrator, the engine stubbed at its two ends. Invented names only."""
import pytest

from test_one_check_wired import BOARD, _on, _rw, _run, _delta_frames
from test_orw1235_whole_reply import _REDO
from test_orw408_sentence_rewrite import CLEAN_A, TAIL

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off")]

ARRIVALS = [
    'Bo Lane walks in and sits down beside you. ',
    'The door opens and Bo Lane steps into the room, nodding at everyone. ',
    'Bo Lane comes over from the kitchen and leans on the arm of the sofa. ',
]


@pytest.fixture(autouse=True)
def _no_fe_moves(monkeypatch):
    """Every way the front end could move a houseguest records here; presence must stay as the engine had it."""
    from src import orwell_engine as oe
    moved = []

    async def rec(houseguest_id, room, user=None):
        moved.append((houseguest_id, room))
        return {"status": "moved"}
    monkeypatch.setattr(oe, "move_houseguest", rec)
    return moved


@pytest.mark.parametrize("arrival", ARRIVALS)
def test_a_narrated_arrival_nobody_called_for_is_rewritten_and_the_engine_moves_nobody(monkeypatch, _no_fe_moves, arrival):
    _on(monkeypatch)
    calls = _rw(monkeypatch, _REDO)
    shown, _stored, extra = _run(monkeypatch, [{"deltas": [CLEAN_A, arrival, TAIL]}])
    assert shown.strip() == _REDO and len(calls) == 1, (shown, len(calls))
    assert "Bo Lane" not in shown
    assert len(_delta_frames(extra["chunks"])) == 1, "exactly one text event: the rewrite"
    assert _no_fe_moves == [], "the front end moved nobody for the narrated arrival"


def test_control_an_arrival_the_engine_handed_over_is_shown_as_written(monkeypatch, _no_fe_moves):
    """The same sentence is fine when the engine's own snapshot says the houseguest arrived since the player's last message: nothing is rewritten, and still nobody is moved from the prose."""
    board = {**BOARD, "whereabouts": {**BOARD["whereabouts"], "sinceSend": {"arrived": ["Bo Lane"], "departed": []}}}
    _on(monkeypatch)
    calls = _rw(monkeypatch, _REDO)
    shown, _stored, _extra = _run(monkeypatch, [{"deltas": [CLEAN_A, ARRIVALS[0], TAIL]}], state=board)
    assert calls == [] and "Bo Lane walks in" in shown
    assert _no_fe_moves == []


DEPARTURES = [
    'Ana Reed stands, says nothing, and walks out of the room. ',
    'Ana Reed leaves the room without a word. ',
    'Ana Reed storms off toward the bedrooms. ',
]


@pytest.mark.parametrize("departure", DEPARTURES)
def test_a_narrated_departure_nobody_called_for_is_rewritten_and_nobody_is_moved(monkeypatch, _no_fe_moves, departure):
    """ORW-1288: the same rule the other way: a houseguest the engine has in the room is written leaving it, and the world block did not hand the exit over."""
    _on(monkeypatch)
    calls = _rw(monkeypatch, _REDO)
    shown, _stored, extra = _run(monkeypatch, [{"deltas": [CLEAN_A, departure, TAIL]}])
    assert shown.strip() == _REDO and len(calls) == 1, (shown, len(calls))
    assert _no_fe_moves == []


def test_control_a_departure_the_engine_handed_over_is_shown_as_written(monkeypatch, _no_fe_moves):
    board = {**BOARD, "whereabouts": {**BOARD["whereabouts"], "sinceSend": {"arrived": [], "departed": ["Ana Reed"]}}}
    _on(monkeypatch)
    calls = _rw(monkeypatch, _REDO)
    shown, _stored, _extra = _run(monkeypatch, [{"deltas": [CLEAN_A, DEPARTURES[1], TAIL]}], state=board)
    assert calls == [] and "leaves the room" in shown and _no_fe_moves == []


def test_control_leaving_an_object_is_not_a_departure():
    from routes import chat_helpers as ch
    for s in ("Ana Reed leaves the cup on the counter.", "Ana Reed says she left her notes upstairs.", "Ana Reed walks over to the sink."):
        assert not ch._departure_staged(s, "Ana Reed"), s


def test_a_denied_or_considered_departure_is_not_a_departure():
    from routes import chat_helpers as ch
    for s in ("Ana Reed doesn't leave the room.", "Ana Reed thinks about leaving the room.", "Ana Reed wants to leave the room."):
        assert not ch._departure_staged(s, "Ana Reed"), s


def test_a_departure_finding_names_nobody_so_the_correction_does_not_say_they_are_absent():
    import asyncio
    from src.one_check_rules import presence
    from routes import chat_helpers as ch

    async def fake(owner, text, **kw):
        kw["report"].append((0, text, "Ana Reed", 1))
    snap = {"whereabouts": {"present": ["Ana Reed", "Bo Lane"]}}

    class Ctx:
        owner = "u"
    orig = ch.screen_presence_wall
    ch.screen_presence_wall = fake
    try:
        hits = asyncio.run(presence.presence_hits("Ana Reed leaves the room.", snap, Ctx()))
    finally:
        ch.screen_presence_wall = orig
    assert len(hits) == 1 and hits[0].subject == ""


def test_a_yes_that_carries_a_pledge_keeps_its_offer_answer():
    from src import reading_call as rc
    src = open(rc.__file__, encoding="utf-8").read()
    assert 'p["kind"] in ("pitch", "talk", "promise")' in src

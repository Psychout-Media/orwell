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

"""ORW-408: when the presence wall would cut a sentence (someone not in the room speaking), the reply is quietly redone once from what was shown instead; the wall still cuts a redo that is wrong again. Roles only."""
import pytest

pytestmark = pytest.mark.usefixtures("presence_wall_count_only")  # ORW-1288: these pin the streaming screen's own behaviour (the rule in count mode); the rule is live by default
from test_a2_presence_wall import _house, _state
from test_orw408_sentence_rewrite import CLEAN_A, TAIL, _drive, _rewrite_on  # noqa: F401

_BOARD = _state("living-room", present=["Ana Reed"], house=_house(active=["Ana Reed", "Bo Lane"]))
_PHANTOM = 'Bo Lane says, "I was never gone." '
_REDO = "Ana Reed tops up the kettle."


def _run(monkeypatch, redo, **kw):
    """Returns (what the player's bubble ends up holding, continuation calls, stored round texts, rounds). ORW-1235: the reply is held until checked, so a redo replaces the whole first draft and the player only ever receives the final text."""
    from test_orw1235_whole_reply import _shown
    from src import orwell_engine as oe

    async def board(user=None, timeout=None):
        return dict(_BOARD)
    monkeypatch.setattr(oe, "get_game_state", board)
    extra = {}
    emitted, cont, stored, n = _drive(monkeypatch, rounds_scripts=[{"deltas": [CLEAN_A, _PHANTOM, TAIL]}], redo=redo, state=_BOARD, extra=extra, **kw)
    return (_shown(extra["chunks"]) if kw.get("flag") != "0" else emitted), cont, stored, n


def test_a_phantom_speaker_is_redone_once_and_the_redo_names_who_is_here(monkeypatch):
    emitted, cont, stored, _ = _run(monkeypatch, _REDO)
    assert "Bo Lane" not in emitted and TAIL.strip() not in emitted
    assert emitted.strip() == _REDO and stored[0] == emitted.strip()  # ORW-1235: the redo is the whole reply, not the kept sentence plus a continuation
    assert len(cont) == 1 and "Only Ana Reed is in the room with the player" in cont[0][-1]["content"]


def test_a_redo_that_stages_them_again_is_still_cut_by_the_wall(monkeypatch):
    emitted, cont, _, _ = _run(monkeypatch, "Bo Lane says, \"Still here.\" " + _REDO)
    assert "Bo Lane" not in emitted and _REDO not in emitted and len(cont) == 1  # ORW-1235: a second failure is the short plain line, never the redo with a hole
    assert emitted.strip() == "Ana Reed is the only one here with you right now."


def test_with_the_rewrite_off_the_wall_cuts_as_before(monkeypatch):
    emitted, cont, _, _ = _run(monkeypatch, _REDO, flag="0")
    assert "Bo Lane" not in emitted and TAIL.strip() in emitted and cont == []

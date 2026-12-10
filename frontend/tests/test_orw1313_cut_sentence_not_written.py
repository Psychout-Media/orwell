"""ORW-1313 (TC-5.3): a promise voiced only in a sentence a not-yet-promoted streaming screen cut is not written. Real game-turn loop, stubbed model and engine, invented names.
The narrator's recordInteraction carried a houseguest's assurance, made on the text BEFORE the screen cut a sentence; the check then passed the shorter reply that was shown. The held assurance
used to be written on that pass, a promise the player never saw. Now a turn the guards cut from writes nothing from the tool call, and the back-fill reads what was shown."""
import pytest

from test_one_check_wired import _on, _rw  # noqa: F401
from test_one_check_wired_review import _drive2
from test_orw1313_shown_promise_real_loop import (  # noqa: F401  (fixtures ride along)
    STATE, T_ID, TAL, ANA, RI, VOTE_LINE, _RealToolPath, _reading_call_off, backfill, engine_writes)

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off"), pytest.mark.usefixtures("converted_rules_promoted")]

SHOWN = f"{TAL} tops up his mug. {ANA} keeps stirring her tea."
CUT = f"{TAL} promises the player his vote this week, just like in Season 25."


def test_a_promise_voiced_only_in_a_cut_sentence_is_not_written(monkeypatch, backfill, engine_writes):
    scenes, held = engine_writes
    _on(monkeypatch)
    _rw(monkeypatch, "UNUSED")
    shown, _c, _r = _drive2(_RealToolPath(monkeypatch, scenes), [{"deltas": [f"{TAL} tops up his mug. {CUT} {ANA} keeps stirring her tea."], "calls": RI}, {"deltas": []}],
                            state=STATE, owner="o1313-cut")
    assert shown.strip() == SHOWN, "the screen cut the sentence that held the promise"
    assert scenes and all("assurance" not in s for s in scenes)
    assert held == [], "the check passed the shorter reply, but the tool call was made on the text before the cut: nothing is written from it"
    assert all("Season 25" not in b["narration"] and T_ID not in b["skip_by"] for b in backfill), "the back-fill (it runs only on a promise word in the shown text) reads what was shown and is not stood down"


def test_with_no_cut_the_passed_reply_still_writes_the_held_assurance(monkeypatch, backfill, engine_writes):
    scenes, held = engine_writes
    _on(monkeypatch)
    _rw(monkeypatch, "UNUSED")
    shown, _c, _r = _drive2(_RealToolPath(monkeypatch, scenes), [{"deltas": [VOTE_LINE], "calls": RI}, {"deltas": []}], state=STATE, owner="o1313-nocut")
    assert shown.strip() == VOTE_LINE
    assert held == [{"from": T_ID, "kind": "vote", "with": [T_ID]}]

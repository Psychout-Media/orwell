"""ORW-1331 B1 (for /play): under the hold, `{"type":"held"}` goes out once when the first piece of prose is taken into the hold, and `{"type":"held_end","redo":N,"fallback":bool}`
goes out just before the one delivered delta. Additive: the chat route relays them like keepalive; the classic page's WS splice turns them into the "writing" place-holder
(ORW-1306, test_orw1306_held_writing*.py) and returns before the delta branch, so they never reach the reply; the SSE loop only counts them as stream activity. With the hold off, neither is sent. Stubbed model, invented names."""
from pathlib import Path

import pytest

from test_orw1235_whole_reply import _BOARD, _PHANTOM, _REDO, _frames, _hold_off, _run
from test_orw408_sentence_rewrite import CLEAN_A, TAIL, _drive

ROOT = Path(__file__).resolve().parents[1]


def _types(extra):
    return [(i, d) for i, d in _frames(extra["chunks"]) if d.get("type") in ("held", "held_end") or ("delta" in d and not d.get("thinking"))]


def test_held_once_held_end_once_and_in_order(monkeypatch):
    extra = {}
    _run(monkeypatch, [CLEAN_A, "Rain taps the glass. ", TAIL], "", extra=extra)
    seq = _types(extra)
    kinds = [d.get("type") or "delta" for _, d in seq]
    assert kinds == ["held", "held_end", "delta"], kinds
    end = seq[1][1]
    assert end == {"type": "held_end", "redo": 0, "fallback": False}
    i_metrics = next(i for i, d in _frames(extra["chunks"]) if d.get("type") == "metrics")
    assert seq[2][0] < i_metrics


@pytest.mark.usefixtures("presence_wall_count_only")  # ORW-1288: the presence wall is a go-live rule of the one check now; this test scripts the streaming screen's rewrite
def test_a_rewritten_turn_reports_its_redo(monkeypatch):
    extra = {}
    _run(monkeypatch, [CLEAN_A, _PHANTOM, TAIL], _REDO, extra=extra)
    ends = [d for _, d in _frames(extra["chunks"]) if d.get("type") == "held_end"]
    assert len(ends) == 1 and ends[0]["redo"] >= 1 and isinstance(ends[0]["fallback"], bool)


def test_the_hold_off_sends_neither(monkeypatch):
    _hold_off(monkeypatch)
    extra = {}
    _drive(monkeypatch, rounds_scripts=[{"deltas": [CLEAN_A, TAIL]}], redo="", state=_BOARD, extra=extra)
    assert not [d for _, d in _frames(extra["chunks"]) if d.get("type") in ("held", "held_end")]


def test_the_route_relays_them_and_the_classic_page_never_renders_them_as_reply():
    routes = ROOT.joinpath("routes", "chat_routes.py").read_text(encoding="utf-8")
    assert 'data.get("type") in ("keepalive", "held", "held_end")' in routes
    splice = ROOT.joinpath("static", "js", "chatWsSplice.js").read_text(encoding="utf-8")
    held, end = "if (d.type === 'held') { _wsShowWriting(); _onWsChatFrame._afterHeldEnd = false; return; }", "if (d.type === 'held_end') { _wsCancelPendingWriting(); _onWsChatFrame._afterHeldEnd = true; return; }"
    assert held in splice and end in splice  # ORW-1306: the place-holder, and (PR 3) held_end marks the next delta as the whole reply; nothing is rendered
    assert splice.index(held) < splice.index("if (typeof d.delta === 'string')") and splice.index(end) < splice.index("if (typeof d.delta === 'string')")
    chat = ROOT.joinpath("static", "js", "chat.js").read_text(encoding="utf-8")
    assert "json.type === 'keepalive' || json.type === 'held' || json.type === 'held_end')" in chat  # stream activity only: resets the idle timer, renders nothing

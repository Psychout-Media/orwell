"""ORW-1351: the casting -> game hand-off turn. With `game_hold_until_checked` ON, the move-in narration (every round after createCharacter finalizes) is held and delivered whole before
the turn's metrics; casting turns that do not finalize stream as before; the setting OFF changes nothing. Stubbed model, roles only."""
import json

from test_orw408_sentence_rewrite import _drive, _rewrite_on  # noqa: F401

_FINAL = json.dumps({"started": True})
_CALLS = [{"name": "createCharacter", "arguments": "{}"}]
_BEFORE = "Welcome to the interview. "
_MOVE_A, _MOVE_B = "The doors swing open. ", "Everyone cheers."


def _deltas(chunks):
    return [(i, json.loads(c[6:])["delta"]) for i, c in enumerate(chunks) if c.startswith('data: {"delta"')]


def _metrics_at(chunks):
    return next(i for i, c in enumerate(chunks) if c.startswith("data: {") and json.loads(c[6:]).get("type") == "metrics")


def _run(monkeypatch, rounds, output):
    extra = {"exec_output": output}
    _drive(monkeypatch, rounds_scripts=rounds, extra=extra, game_mode="casting")
    return extra["chunks"]


def test_handoff_move_in_is_held_and_delivered_whole_before_metrics(monkeypatch):
    chunks = _run(monkeypatch, [{"deltas": [_BEFORE], "calls": _CALLS}, {"deltas": [_MOVE_A, _MOVE_B]}], _FINAL)
    d = _deltas(chunks)
    assert d[0][1].strip() == _BEFORE.strip(), "the pre-finalize casting text streams as today"
    assert d[-1][1].strip() == (_MOVE_A + _MOVE_B).strip(), "the move-in arrives as ONE delta"
    assert not [x for _, x in d[:-1] if _MOVE_A.strip() in x or "cheers" in x], "no sentence of it went out before"
    assert d[-1][0] < _metrics_at(chunks)
    assert not any(json.loads(c[6:]).get("type") == "_held" for c in chunks if c.startswith("data: {")), "the arm note never reaches the client"


def test_casting_turn_that_does_not_finalize_streams_as_before(monkeypatch):
    chunks = _run(monkeypatch, [{"deltas": ["One. ", "Two. ", "Three."]}], _FINAL)
    d = _deltas(chunks)
    assert len(d) >= 2 and "".join(x for _, x in d).split() == ["One.", "Two.", "Three."], "streamed piece by piece, as before"


def test_hold_off_streams_the_move_in_live(monkeypatch):
    from src import settings as st
    real = st.get_setting
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: False if k == "game_hold_until_checked" else real(k, d))
    chunks = _run(monkeypatch, [{"deltas": [_BEFORE], "calls": _CALLS}, {"deltas": [_MOVE_A, _MOVE_B]}], _FINAL)
    d = _deltas(chunks)
    assert len(d) >= 3, "hold off: the move-in streams live, piece by piece"
    assert "".join(x for _, x in d).split() == (_BEFORE + _MOVE_A + _MOVE_B).split()

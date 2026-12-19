"""ORW-1718: a held reply is saved as it was delivered.

Under hold-until-checked (ORW-1235) the client gets a game turn's prose as ONE delta, but the turn's `metadata.round_texts` kept one entry per tool round, and a reload
(chatRenderer.addMessage's agent multi-bubble reconstruction) paints one bubble per non-empty round. So a reply with prose in two tool rounds was one bubble live and
two after the end-of-run settle: the layout changed after the player had read it. Now the saved row's round texts hold the delivered text in ONE round (the way the
one check's rewrite already stores its text), the per-round split is kept for the admin/transcript readers under `metadata.held_round_texts` (admin-only, like
`admin_engine_results`), and an unheld turn saves exactly as before. Roles only; invented lines."""
import importlib
import json
import pathlib

import pytest

from routes import chat_helpers
from src import guard_cuts

al = importlib.import_module("src.agent_loop")
_FE_DIR = pathlib.Path(__file__).resolve().parent.parent


def _load_o408():
    import importlib.util
    spec = importlib.util.spec_from_file_location("o408_for_1718", _FE_DIR / "tests" / "test_orw408_sentence_rewrite.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


o408 = _load_o408()
pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off")]
_OWNER = "orw1718"

R1 = "The kitchen is quiet. A cup is set down. "
R2 = "The hall goes still. A door clicks shut."
CALLS = [{"name": "advanceGame", "arguments": "{}"}]


@pytest.fixture(autouse=True)
def _fresh(monkeypatch, tmp_path):
    from src import orwell_sync_ledger as led
    monkeypatch.setattr(led, "LEDGER_PATH", tmp_path / "orwell_sync_ledger.json")
    guard_cuts.reset_for_tests()
    led.clear(_OWNER)
    yield
    guard_cuts.reset_for_tests()


class _Sess:
    model = "m"
    endpoint_url = "u"

    def __init__(self):
        self.history = []

    def add_message(self, m):
        self.history.append(m)


class _SM:
    def save_sessions(self):
        pass


def _metrics(chunks):
    for c in chunks:
        if c.startswith("data: {"):
            d = json.loads(c[6:])
            if d.get("type") == "metrics":
                return d["data"]
    raise AssertionError("no metrics")


def _turn(monkeypatch, *, hold_off=False):
    """Drive the real loop (two prose rounds, a tool call between them), then save it the way the route does: the delivered deltas as the content, the metrics as
    the metadata. Returns (delivered text, the saved row, the prose deltas the client received)."""
    extra = {}
    emitted, _c, _s, _n = o408._drive(monkeypatch, rounds_scripts=[{"deltas": [R1], "calls": CALLS}, {"deltas": [R2]}], redo="", owner=_OWNER, extra=extra, hold_off=hold_off)
    deltas = [json.loads(c[6:])["delta"] for c in extra["chunks"] if c.startswith("data: {") and "delta" in json.loads(c[6:]) and not json.loads(c[6:]).get("thinking")]
    sess = _Sess()
    chat_helpers.save_assistant_response(sess, _SM(), "s1718", emitted, _metrics(extra["chunks"]), game=True, incognito=True, owner=_OWNER)
    assert len(sess.history) == 1, "one row per turn, as before"
    return emitted, sess.history[0], deltas


def _bubbles(md):
    """What a reload paints: one bubble per non-empty round text (chatRenderer.addMessage / chatReconcile._expectedVisibleBubbleCount)."""
    return [t for t in (md.get("round_texts") or []) if (t or "").strip()]


def test_a_held_two_round_reply_is_saved_as_one_round_holding_the_delivered_text(monkeypatch):
    emitted, row, deltas = _turn(monkeypatch)
    assert len(deltas) == 1, f"precondition: the hold delivered the reply as one delta, got {deltas!r}"
    md = row.metadata
    assert md.get("tool_events"), "precondition: a tool turn (the reload takes the multi-bubble path)"
    assert row.content == emitted, "the saved text is the delivered text"
    assert _bubbles(md) == [row.content], f"one bubble on reload holding exactly the delivered text, got {md.get('round_texts')!r}"
    assert chat_helpers._round_join_exact(md["round_texts"]) == row.content
    assert R1.strip() in row.content and R2.strip() in row.content and row.content.index(R1.strip()) < row.content.index(R2.strip()), "order kept"


def test_the_per_round_split_is_kept_for_the_transcript_readers_and_withheld_from_the_player(monkeypatch):
    _emitted, row, _d = _turn(monkeypatch)
    md = row.metadata
    split = md.get("held_round_texts")
    assert isinstance(split, list) and [t.strip() for t in split if t.strip()] == [R1.strip(), R2.strip()], f"the per-round split is kept: {split!r}"
    assert len(split) == len(md["round_texts"]), "same number of rounds: a tool event's round number still indexes both"
    from core.models import public_metadata
    shown = public_metadata(dict(md))
    assert "held_round_texts" not in shown, "no player-facing reader (history, mirror, provider context) carries the split: the player was shown one block"
    assert _bubbles(shown) == [row.content]
    assert "held_round_texts" not in public_metadata({"held_round_texts": ["forged"], "tool_events": []}), "never client-writable"


def test_an_unheld_turn_saves_exactly_as_before(monkeypatch):
    emitted, row, deltas = _turn(monkeypatch, hold_off=True)
    md = row.metadata
    assert len(deltas) > 1, "precondition: the hold is off, the reply streamed"
    assert "held_round_texts" not in md and "held_reply" not in md
    assert [t.strip() for t in _bubbles(md)] == [R1.strip(), R2.strip()], f"one round text per round, as today: {md.get('round_texts')!r}"


def test_a_held_single_round_reply_is_unchanged(monkeypatch):
    extra = {}
    emitted, *_ = o408._drive(monkeypatch, rounds_scripts=[{"deltas": [R1], "calls": CALLS}, {"deltas": []}], redo="", owner=_OWNER, extra=extra)
    sess = _Sess()
    md_in = _metrics(extra["chunks"])
    chat_helpers.save_assistant_response(sess, _SM(), "s1718", emitted, md_in, game=True, incognito=True, owner=_OWNER)
    md = sess.history[0].metadata
    assert "held_round_texts" not in md, "one prose round is one bubble already: nothing to collapse"


def test_save_collapses_only_a_held_row_and_puts_the_text_where_the_last_prose_round_was():
    events = [{"round": 1, "tool": "advanceGame", "exit_code": 0, "output": "{}"}, {"round": 3, "tool": "whereabouts", "exit_code": 0, "output": "{}"}]
    content = "One two.\n\nThree four."
    sess = _Sess()
    chat_helpers.save_assistant_response(sess, _SM(), "s", content, {"round_texts": ["One two.", "Three four.", ""], "tool_events": events, "held_reply": True},
                                         game=True, incognito=True, owner=_OWNER)
    md = sess.history[0].metadata
    assert md["round_texts"] == ["", content, ""] and md["held_round_texts"] == ["One two.", "Three four.", ""]
    assert "held_reply" not in md, "the marker is the loop's note to the save, never stored"
    sess2 = _Sess()
    chat_helpers.save_assistant_response(sess2, _SM(), "s", content, {"round_texts": ["One two.", "Three four.", ""], "tool_events": events},
                                         game=True, incognito=True, owner=_OWNER)
    assert sess2.history[0].metadata["round_texts"] == ["One two.", "Three four.", ""] and "held_round_texts" not in sess2.history[0].metadata

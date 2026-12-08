"""ORW-1360 (R4-D11, third pass): the opening of a reply is judged once per turn. Real `stream_agent_loop` with stubbed rounds, plus the per-chunk helper. Invented lines."""
import importlib

import pytest

from src import guard_cuts

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off")]

al = importlib.import_module("src.agent_loop")
t408 = importlib.import_module("test_orw408_sentence_rewrite")
ledger = importlib.import_module("src.orwell_sync_ledger")

CALLS = [{"name": "advanceGame", "arguments": "{}"}]
OWNER = "orw1360open"
TEXT1 = "I can't continue this roleplay. I can't honour that request, Dana says. Kai nods."


@pytest.fixture(autouse=True)
def _reading_call_off(monkeypatch):
    """ORW-1300: these tests script the narrator's own turn with a stub model, which is the reading-call-off (rollback) path."""
    monkeypatch.setenv("ORWELL_READING_CALL", "0")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setenv("ORWELL_PREDISPLAY_REWRITE", "0")
    ledger._PENDING_BELTS.clear()
    guard_cuts.reset_for_tests()
    yield


def _run(monkeypatch, scripts):
    return t408._drive(monkeypatch, rounds_scripts=scripts, state={"asleep": []}, owner=OWNER)


def _chunks(deltas):
    buf, out = "", []
    for d in deltas:
        buf += d
        complete, buf = al._split_complete_sentences(buf)
        if complete:
            out.append(complete)
    if buf:
        out.append(buf)
    return out


def _screen_turn(chunk_lists):
    """Feed rounds of chunks through the per-chunk helper as the live loop does; returns the text shown."""
    opened, shown_all = False, ""
    for chunks in chunk_lists:
        shown = ""
        for c in chunks:
            rr, clean, _hit, opened = al._screen_reply_chunk(OWNER, 1, shown + c, c, shown, c, opened)
            shown += clean
        shown_all += shown
    return shown_all


def test_1_streamed_and_whole_give_the_same_result():
    expect = " I can't honour that request, Dana says. Kai nods."
    whole = _screen_turn([[TEXT1]])
    words = _screen_turn([_chunks(TEXT1.replace(" ", " \x00").split("\x00"))])
    assert whole.strip() == words.strip() == expect.strip()


def test_2_a_later_round_after_a_tool_call_is_never_an_opening(monkeypatch):
    later = "I can't help with that request, Dana says. Kai nods."
    emitted, *_ = _run(monkeypatch, [{"deltas": ["The kitchen is quiet. "], "calls": CALLS}, {"deltas": [later]}])
    assert "I can't help with that request, Dana says." in emitted


def test_3_a_first_round_with_no_reply_text_leaves_the_opening_for_the_next_round(monkeypatch):
    emitted, *_ = _run(monkeypatch, [{"deltas": [], "calls": CALLS}, {"deltas": ["As an AI, I can't continue this roleplay. Kai nods."]}])
    assert "As an AI" not in emitted and "Kai nods." in emitted


def test_4_a_reply_written_again_after_a_refusal_starts_a_fresh_opening(monkeypatch):
    refusal = "I'm sorry, but I can't continue with this request."
    emitted, *_ = _run(monkeypatch, [{"deltas": [refusal]}, {"deltas": [refusal]}])
    assert "sorry" not in emitted.lower() and "can't continue" not in emitted


def test_the_opening_is_judged_once_even_when_the_first_sentence_is_dropped_by_another_guard():
    # first chunk is whitespace-only reply text from the guard's view, the second is the real first sentence
    assert _screen_turn([["I can't continue this roleplay. ", "I can't continue this request. "]]).strip() == "I can't continue this request."

"""ORW-1765: a whole reply that is the same as one of the narrator's last replies in this conversation (after whitespace and markup are normalized) must not reach the player. Real reply
path (the held reply, the one check, its rewrite), stubbed model and engine, roles only."""
import pytest

from test_one_check_wired import BOARD, _on, _rw, _run, _clean, _reading_call_off  # noqa: F401
from test_orw408_sentence_rewrite import _drive, _rewrite_on  # noqa: F401
from test_orw1235_whole_reply import _route_text

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off"), pytest.mark.usefixtures("converted_rules_promoted")]

REPLY = ("The kitchen is quiet. The kettle clicks off and Ana Reed pours two mugs without a word. "
         "Rain taps the glass while the house waits for whatever comes next.")
FRESH = "Ana Reed slides a mug across the counter and nods toward the door. The hallway light flickers once."


def _turn(monkeypatch, deltas, history, owner="o1765"):
    from src import orwell_engine as oe

    async def board(user=None, timeout=None):
        return dict(BOARD)
    monkeypatch.setattr(oe, "get_game_state", board)
    extra = {}
    _drive(monkeypatch, rounds_scripts=[{"deltas": deltas}], state=BOARD, owner=owner, extra=extra, history=history)
    return _route_text(extra["chunks"])


def _hist(*replies):
    out = []
    for r in replies:
        out += [{"role": "user", "content": "I wait."}, {"role": "assistant", "content": r}]
    return out


def test_a_reply_identical_to_the_last_reply_does_not_reach_the_player(monkeypatch):
    _on(monkeypatch)
    calls = _rw(monkeypatch, FRESH)
    shown = _turn(monkeypatch, [REPLY], _hist(REPLY))
    assert shown.strip() != REPLY.strip()
    assert shown.strip() == FRESH and len(calls) == 1


def test_the_rewrite_note_names_the_repeat_and_the_new_beat(monkeypatch):
    _on(monkeypatch)
    calls = _rw(monkeypatch, FRESH)
    _turn(monkeypatch, [REPLY], _hist(REPLY))
    note = calls[0][-1]["content"]
    assert calls[0][-1]["role"] == "user" and "word for word" in note and "earlier replies" in note and "newest beat" in note
    assert calls[0][-2] == {"role": "assistant", "content": REPLY}


def test_a_rewrite_that_repeats_again_ends_as_the_plain_line_never_the_repeat(monkeypatch):
    _on(monkeypatch)
    calls = _rw(monkeypatch, REPLY)
    shown = _turn(monkeypatch, [REPLY], _hist(REPLY))
    assert REPLY not in shown and "Ana Reed is the only one here with you right now." in shown
    assert len(calls) == 2


def test_any_of_the_last_six_replies_counts_not_only_the_last(monkeypatch):
    _on(monkeypatch)
    _rw(monkeypatch, FRESH)
    others = [f"Rain number {i} runs down the window while the house settles in for the evening." for i in range(4)]
    shown = _turn(monkeypatch, [REPLY], _hist(REPLY, *others))
    assert shown.strip() == FRESH


def test_whitespace_and_markup_do_not_hide_the_repeat(monkeypatch):
    _on(monkeypatch)
    _rw(monkeypatch, FRESH)
    marked = "**" + REPLY.replace(". ", ".\n\n") + "**"
    shown = _turn(monkeypatch, [marked], _hist(REPLY))
    assert shown.strip() == FRESH


def test_the_repeat_is_found_however_the_stream_is_cut(monkeypatch):
    _on(monkeypatch)
    _rw(monkeypatch, FRESH)
    whole = _turn(monkeypatch, [REPLY], _hist(REPLY), owner="o1765-whole")
    cuts = [REPLY[:17], REPLY[17:60], REPLY[60:61], REPLY[61:]]
    split = _turn(monkeypatch, cuts, _hist(REPLY), owner="o1765-split")
    assert whole == split and whole.strip() == FRESH


# ---- negatives ----------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name,history", [
    ("older than six", None),
    ("one sentence differs", "different"),
    ("no history", ()),
])
def test_a_reply_that_is_not_an_exact_repeat_of_a_recent_one_is_shown(monkeypatch, name, history):
    _on(monkeypatch)
    calls = _rw(monkeypatch, FRESH)
    if name == "older than six":
        hist = _hist(REPLY, *[f"Rain number {i} runs down the window while the house settles in for the evening." for i in range(6)])
    elif name == "one sentence differs":
        hist = _hist(REPLY.replace("Rain taps the glass", "Wind taps the glass"))
    else:
        hist = []
    shown = _turn(monkeypatch, [REPLY], hist)
    assert shown.strip() == REPLY and calls == []


def test_a_short_reply_is_never_judged(monkeypatch):
    from src.one_check_rules import repeat_reply as rr
    assert rr.repeat_reply_hits("Okay, noted.", {}, type("C", (), {"prior_replies": ("Okay, noted.",)})()) == []
    assert rr.repeat_reply_hits("The HOH looks up.", {}, type("C", (), {"prior_replies": ("The HOH looks up.",)})()) == []


def test_a_repeated_structured_line_inside_a_longer_reply_is_not_a_whole_repeat():
    from src.one_check_rules import repeat_reply as rr
    line = "The nominees stand on the stage while the house watches in silence."
    ctx = type("C", (), {"prior_replies": (line,)})()
    assert rr.repeat_reply_hits(line, {}, ctx), "the whole reply equal to an earlier whole reply is a repeat"
    assert rr.repeat_reply_hits(line + " Ana Reed lowers her eyes.", {}, ctx) == []


def test_the_turns_own_rounds_are_not_history(monkeypatch):
    from src.one_check_turn import prior_replies
    msgs = [{"role": "system", "content": "n"}] + _hist("A" * 50, "B" * 50) + [{"role": "user", "content": "x"}, {"role": "assistant", "content": None, "tool_calls": []}]
    assert prior_replies(msgs) == ("A" * 50, "B" * 50)

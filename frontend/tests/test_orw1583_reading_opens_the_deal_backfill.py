"""ORW-1583: a traded promise in words no list knows ("your name doesn't go on my board") must still reach the deal back-up. Roles only."""
import importlib
import inspect

importlib.import_module("src.agent_tools")
al = importlib.import_module("src.agent_loop")
rt = importlib.import_module("src.reading_turn")

ANSWER = "Then I'll give you the same back: if I get that key, your name doesn't go on my board."


def _read(*proposals, outcome="read"):
    rt.start_turn("u1583")
    rt.put("u1583", "m", {"outcome": outcome, "proposals": list(proposals), "latencyMs": 1})


def test_the_word_list_alone_misses_the_answer_seen_live():
    assert not al._DEAL_SIGNAL_RE.search(ANSWER)


def test_a_read_pitch_or_promise_opens_the_backup():
    for p in ({"kind": "promise"}, {"kind": "pitch", "dealKind": "safety"}, {"kind": "pitch"}):
        _read({"kind": "talk"}, p)
        assert al._reading_heard_a_deal("u1583"), p


def test_talk_other_social_asks_and_a_failed_reading_do_not():
    for p in ({"kind": "talk"}, {"kind": "pitch", "socialKind": "confide"}):
        _read(p)
        assert not al._reading_heard_a_deal("u1583"), p
    _read({"kind": "pitch"}, outcome="fallback:empty")
    assert not al._reading_heard_a_deal("u1583")
    rt.start_turn("u1583")
    assert not al._reading_heard_a_deal("u1583"), "last turn's reading never stands for this one"


def test_the_loop_gate_asks_the_reading():
    src = inspect.getsource(al)
    gate = src[src.index("_want_deal = (_turn_deal_nudges"):][:600]
    assert "_reading_heard_a_deal(owner)" in gate and "not _pitch_disposed(owner)" in gate

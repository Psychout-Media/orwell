"""ORW-1294 (TC-3.6) slice B: a promise the reading proposes is disposed by the engine at once, and the old promise paths stand down for that message."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from src import reading_call as rc  # noqa: E402
from src import reading_dispose as rd  # noqa: E402

ROSTER = {"npc:1": "Role One", "npc:2": "Role Two", "npc:3": "Role Three"}
ROOMS = ["kitchen", "living-room"]


def _raw(proposals):
    return [{"name": rc.TOOL_NAME, "arguments": {"proposals": proposals}}]


class _Engine:
    def __init__(self, outcome="recorded"):
        self.calls, self.outcome = [], outcome

    async def dispose_promise(self, what, to, subject=None, text=None, conditional=False, expected_beat_seq=None, idempotency_key=None, user=None):
        self.calls.append(dict(what=what, to=list(to), subject=subject, text=text, conditional=conditional, key=idempotency_key))
        return {"outcome": self.outcome, "what": what, "to": list(to), "heardBy": []}


def test_the_reading_keeps_a_typed_promise_and_drops_a_bad_one():
    ok = {"kind": "promise", "targets": {"ids": ["npc:1"]}, "words": "I'll keep you safe", "promise": {"what": "no-nominate", "conditional": False}}
    bad = {"kind": "promise", "targets": {"ids": ["npc:1"]}, "words": "x", "promise": {"what": "make-it-rain"}}
    out = rc.validate(_raw([ok, bad]), roster=ROSTER, rooms=ROOMS)
    assert out[0]["promise"] == {"what": "no-nominate", "conditional": False}
    assert "promise" not in out[1]


def test_a_conditional_flag_and_a_known_subject_survive_an_unknown_subject_does_not():
    p = {"kind": "promise", "targets": {"ids": ["npc:1"]}, "words": "w", "promise": {"what": "no-evict-vote", "conditional": True, "subject": "npc:9"}}
    out = rc.validate(_raw([p]), roster=ROSTER, rooms=ROOMS)
    assert out[0]["promise"] == {"what": "no-evict-vote", "conditional": True}


def test_a_promise_proposal_goes_to_the_engine_and_marks_the_message():
    eng = _Engine()
    props = [{"kind": "promise", "targets": {"ids": ["npc:1", "npc:7"]}, "words": "I won't put you up", "pressed": [], "promise": {"what": "no-nominate", "conditional": False}}]
    n = asyncio.run(rd.dispose_promises(props, user="u1", text="I won't put you up", roster=ROSTER, client_msg_id="m1", engine=eng))
    assert n == 1 and eng.calls == [dict(what="no-nominate", to=["npc:1"], subject=None, text="I won't put you up", conditional=False, key="promise:m1:0")]
    assert rd.promise_took("u1") and not rd.promise_took("u2")


def test_a_conditional_is_sent_with_its_flag_and_the_engines_refusal_still_stands_for_the_message():
    eng = _Engine("refused")
    props = [{"kind": "promise", "targets": {"ids": ["npc:1"]}, "words": "if you win I'd keep you", "pressed": [], "promise": {"what": "no-nominate", "conditional": True}}]
    rd._PROMISE_TOOK.pop("u3", None)
    n = asyncio.run(rd.dispose_promises(props, user="u3", text="t", roster=ROSTER, engine=eng))
    assert n == 0 and eng.calls[0]["conditional"] is True
    assert rd.promise_took("u3")  # a refusal is the engine's verdict: the belts do not write it anyway


def test_no_typed_promise_or_no_one_named_marks_nothing_so_the_old_paths_run():
    eng = _Engine()
    rd._PROMISE_TOOK.pop("u4", None)
    for props in ([{"kind": "promise", "targets": {"ids": ["npc:1"]}, "words": "w"}],
                  [{"kind": "promise", "targets": {"ids": []}, "words": "w", "promise": {"what": "final-two", "conditional": False}}],
                  [{"kind": "talk", "targets": {"ids": ["npc:1"]}, "words": "w"}]):
        assert asyncio.run(rd.dispose_promises(props, user="u4", text="t", roster=ROSTER, engine=eng)) == 0
    assert not eng.calls and not rd.promise_took("u4")


def test_an_engine_failure_is_fail_soft_and_marks_nothing():
    class _Down:
        async def dispose_promise(self, *a, **k):
            raise RuntimeError("engine down")
    rd._PROMISE_TOOK.pop("u5", None)
    props = [{"kind": "promise", "targets": {"ids": ["npc:1"]}, "words": "w", "promise": {"what": "final-two", "conditional": False}}]
    assert asyncio.run(rd.dispose_promises(props, user="u5", text="t", roster=ROSTER, engine=_Down())) == 0
    assert not rd.promise_took("u5")


def test_the_mark_belongs_to_its_own_message_and_a_new_message_clears_it():
    eng = _Engine()
    props = [{"kind": "promise", "targets": {"ids": ["npc:1"]}, "words": "w", "pressed": [], "promise": {"what": "final-two", "conditional": False}}]
    rd._PROMISE_TOOK.pop("u6", None)
    asyncio.run(rd.dispose_promises(props, user="u6", text="I'll take you to the final two", roster=ROSTER, engine=eng))
    assert rd.promise_took("u6", "I'll take you to the final two") and rd.promise_took("u6")
    assert not rd.promise_took("u6", "a different message later")  # a later message never inherits it


def test_a_new_message_clears_the_mark_even_when_the_reading_returns_early():
    rd._PROMISE_TOOK["u7"] = rd._msg_key("old words")
    ok = asyncio.run(rd.dispose_before_narrator("", "u7", None))  # an empty message returns before any reading
    assert ok is False and not rd.promise_took("u7")


def test_the_belts_read_the_mark_only_with_the_reading_on_so_off_is_byte_identical(monkeypatch):
    from src import agent_loop as al
    rd._PROMISE_TOOK["u8"] = rd._msg_key("I won't put you up")
    monkeypatch.setattr(rc, "enabled", lambda: False)
    assert al._reading_promised("u8", "I won't put you up") is False  # off after a mark: the belts run exactly as before
    monkeypatch.setattr(rc, "enabled", lambda: True)
    assert al._reading_promised("u8", "I won't put you up") is True
    assert al._reading_promised("u8", "something else") is False
    assert al._reading_promised("nobody", "I won't put you up") is False  # a failed reading marked nothing


def test_the_scene_belt_drops_only_the_players_own_promise_when_the_reading_took_it():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(here, "src", "agent_loop.py")).read()
    i = src.index("if _reading_promised(owner, last_user) or _reading_read_message(owner, last_user):  # ORW-1294")
    block = src[i:i + 500]
    assert 'assurance and "from" not in assurance' in block and 'promise and "from" not in promise' in block  # a houseguest's promise ("from" set) is untouched
    assert "and not _reading_promised(owner, _last_user_for_confide))  # ORW-1294" in src                    # the voiced-promise belt
    pc = open(os.path.join(here, "src", "plan_commit.py")).read()
    assert "_rc_pc.enabled() and (_rd.promise_took(owner) or _rd.read_decided(owner))" in pc


def test_a_usable_read_marks_the_message_so_the_reading_decides_the_players_promise_even_with_none_proposed(monkeypatch):
    """ORW-1069 slice 3: the reading read this message and proposed no promise (a view, a hedge, a condition, a houseguest's words): the belts do not write the player's own promise from a word list."""
    from src import agent_loop as al
    monkeypatch.setattr(rc, "enabled", lambda: True)
    assert rd.read_decided("u9", "I might maybe keep you") is False
    asyncio.run(rd.dispose_before_narrator("I might maybe keep you", "u9", None, reading={"outcome": "read", "proposals": [{"kind": "talk", "targets": {"ids": []}}]}, engine=_Engine()))
    assert rd.read_decided("u9", "I might maybe keep you") is True and rd.read_decided("u9", "another message") is False
    assert al._reading_read_message("u9", "I might maybe keep you") is True
    monkeypatch.setattr(rc, "enabled", lambda: False)
    assert al._reading_read_message("u9", "I might maybe keep you") is False  # reading off: every belt runs as before
    asyncio.run(rd.dispose_before_narrator("", "u9", None))
    assert rd.read_decided("u9") is False  # a new message clears it
    monkeypatch.setattr(rc, "enabled", lambda: True)
    asyncio.run(rd.dispose_before_narrator("hello", "u10", None, reading={"outcome": "fallback:timeout", "proposals": []}, engine=_Engine()))
    assert rd.read_decided("u10") is False  # a failed read decided nothing: the belts and their word lists stand


def test_an_empty_reading_judged_nothing_so_the_belts_still_back_fill_the_players_promise(monkeypatch):
    """ORW-860 playtest bug guard: a reading that came back with no proposals at all (dev corpus promise row 108, fallback:empty) must not stand the promise belts down."""
    monkeypatch.setattr(rc, "enabled", lambda: True)
    for n, res in enumerate(({"outcome": "fallback:empty", "proposals": []}, {"outcome": "read", "proposals": []}, {"outcome": "read"})):
        asyncio.run(rd.dispose_before_narrator("I promise I will keep you safe", f"ue{n}", None, reading=res, engine=_Engine()))
        assert rd.read_decided(f"ue{n}") is False, res
    asyncio.run(rd.dispose_before_narrator("I promise I will keep you safe", "ue9", None, reading={"outcome": "read", "proposals": [{"kind": "talk", "targets": {"ids": []}}]}, engine=_Engine()))
    assert rd.read_decided("ue9") is True  # a real read that proposed only talk did judge

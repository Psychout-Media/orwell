"""ORW-1735: a proposal made in the message that production's call turns into a ceremony gets ONE answering aside from the narrator, never a yes."""
from routes import chat_helpers as ch
from src import reading_turn as rt


def _read(proposals):
    rt.put("u1735", "m1", {"outcome": "read", "proposals": proposals})


def test_a_pitch_in_the_calling_turn_arms_one_aside_that_never_says_yes():
    _read([{"kind": "pitch", "targets": {"ids": []}, "words": "make a pact"}])
    t = ch._ceremony_aside_steer("u1735")
    assert "ONE short line" in t and "never voice a yes" in t
    assert "not now" not in t and "plain no" not in t   # described, not a phrase to copy


def test_no_pitch_no_aside():
    _read([{"kind": "talk", "targets": {"ids": []}}])
    assert ch._ceremony_aside_steer("u1735") == ""


def test_no_aside_when_the_engine_already_answered_the_pitch_this_turn():  # a pact the engine formed (or refused, with its own note) is never contradicted
    from src import reading_dispose as rd
    _read([{"kind": "pitch", "targets": {"ids": ["npc:1"]}, "words": "be allies"}])
    rd._PITCH_DISPOSED.add("u1735")
    try:
        assert ch._ceremony_aside_steer("u1735") == ""
        assert rd.pitch_answered_now("u1735")   # a look, not a take: the one-shot is still there for its own reader
    finally:
        rd._PITCH_DISPOSED.discard("u1735")


def test_no_reading_no_aside():
    rt.clear("u1735")
    assert ch._ceremony_aside_steer("u1735") == ""


def test_the_aside_rides_the_production_call_steer():
    import inspect
    src = inspect.getsource(ch._pre_resolve_npc_ceremony)
    assert "_ceremony_aside_steer(user)" in src and "_production_call_steer(phase, briefing=_arm_b)" in src

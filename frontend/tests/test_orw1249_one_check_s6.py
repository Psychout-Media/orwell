"""ORW-1249 S6 (TC-4.1 clock and part-of-day family): the pre-emission guard's time screens are rules of the one check. Each rule calls the guard's own screen with the check's snapshot and a report
list: no engine read, no re-ground queued. All enter in COUNT mode; only a promoted rule makes the guard keep its sentence for the check. A stated clock time inside speech stays count-only and
cut (the owner question on ORW-1249 is open). Stubbed engine, invented names."""
import asyncio

import pytest

OWNER = "o-s6"
NIGHT = {"phase": "hoh-comp", "timeOfDay": "night", "clockLabel": "11:40pm, Day 2", "asleep": [{"name": "Bo Lane"}], "whereabouts": {"room": "kitchen", "present": []}, "beatSeq": 4}
SMALL_HOURS = {**NIGHT, "timeOfDay": "morning", "clockLabel": "5:30am, Day 3", "earlyMorning": True}
DAY = {**NIGHT, "timeOfDay": "afternoon", "clockLabel": "2:00pm, Day 3", "asleep": [], "earlyMorning": False}
MORNING = {**DAY, "timeOfDay": "morning", "clockLabel": "9:10am, Day 3"}


def _zc(monkeypatch, on):
    import src.settings as st
    real = st.get_setting
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: on if k == "zero_clocks" else real(k, d))


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    from src import one_check, orwell_engine

    async def no_read(*a, **k):
        raise AssertionError("the check must not read the engine")
    monkeypatch.setattr(orwell_engine, "game_status", no_read)
    monkeypatch.setattr(orwell_engine, "get_game_state", no_read)
    one_check.reset_registry()
    yield
    one_check.reset_registry()


def _counted(text, state):
    from routes import chat_helpers as ch
    from src import one_check
    from src.one_check_rules import time as tm
    tm.register()
    q0 = list(ch._reground_segments(ch._desync_key(OWNER)))
    ctx = one_check.CheckContext(OWNER, "game", reader=lambda o: state)
    res = asyncio.run(one_check.run_check(ctx, text))
    assert ctx.reads == 1 and not res.findings
    assert list(ch._reground_segments(ch._desync_key(OWNER))) == q0  # nothing queued for the next turn
    return [c.rule for c in res.counted]


def test_every_rule_is_registered_in_count_mode():
    from src import one_check
    from src.one_check_rules import register_all, time as tm
    register_all()
    for r in tm.RULES + (tm.SPEECH,):
        assert r in one_check.registered_rules() and one_check.rule_mode(r) == one_check.MODE_COUNT


def test_falling_asleep_with_the_clock_still_at_night_is_counted_and_not_in_the_day(monkeypatch):
    _zc(monkeypatch, False)
    assert "unbacked-sleep" in _counted("You drift off to sleep in your bed.", NIGHT)
    assert "unbacked-sleep" not in _counted("You drift off to sleep in your bed.", DAY)


def test_morning_narrated_at_night_is_counted(monkeypatch):
    _zc(monkeypatch, False)
    assert "unbacked-morning" in _counted("Morning comes and the house stirs.", NIGHT)
    assert "unbacked-morning" in _counted("Morning comes and the house stirs.", DAY)  # ORW-520: no truer in the afternoon
    assert "unbacked-morning" not in _counted("Morning comes and the house stirs.", MORNING)


def test_the_house_up_before_the_wake_is_counted(monkeypatch):
    _zc(monkeypatch, False)
    assert "house-awake" in _counted("Everyone is up and chatting in the kitchen.", SMALL_HOURS)
    assert "house-awake" not in _counted("Everyone is up and chatting in the kitchen.", DAY)


def test_a_misstated_time_is_counted_and_the_engines_time_is_not(monkeypatch):
    _zc(monkeypatch, False)
    assert "clock-time" in _counted("The time is 7:00 in the morning.", DAY)
    assert "clock-time" not in _counted("The time is 2:00 in the afternoon.", DAY)


def test_with_zero_clocks_the_narrators_time_and_a_time_in_speech_are_separate_rules(monkeypatch):
    _zc(monkeypatch, True)
    assert _counted("It's 6:15 and the kitchen is quiet.", DAY).count("zero-clock") == 1
    said = _counted('"Meet me at 6:15," Bo Lane whispers.', DAY)
    assert "zero-clock-in-speech" in said and "zero-clock" not in said


# ---- the guard ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def _guard(monkeypatch, text, status, oc_defer, promote=()):
    from src import agent_loop, one_check, orwell_engine
    from src.one_check_rules import time as tm
    tm.register()
    for r in promote:
        one_check.RULE_MODES[r] = one_check.MODE_FINDING

    async def gs(*a, **k):
        return dict(status)
    monkeypatch.setattr(orwell_engine, "game_status", gs)
    monkeypatch.setattr(orwell_engine, "get_game_state", gs)
    return asyncio.run(agent_loop._pre_emission_outcome_guard(text, OWNER, **({"oc_defer": True} if oc_defer else {})))


@pytest.mark.parametrize("oc_defer,promote,kept", [(False, (), False), (True, (), False), (False, ("unbacked-sleep",), False), (True, ("unbacked-sleep",), True)])
def test_the_sleep_cut_stops_only_for_a_promoted_rule_the_check_is_judging(monkeypatch, oc_defer, promote, kept):
    _zc(monkeypatch, False)
    s = "You drift off to sleep in your bed."
    assert (s in _guard(monkeypatch, s, NIGHT, oc_defer, promote)) is kept


@pytest.mark.usefixtures("engine_contradicts_zero_clock")
def test_a_promoted_zero_clock_rule_keeps_the_narrators_time_for_the_check_and_still_cuts_a_time_in_speech(monkeypatch):
    _zc(monkeypatch, True)
    narr, speech = "It's 6:15 and the kitchen is quiet.", '"Meet me at 6:15," Bo Lane whispers.'
    assert narr in _guard(monkeypatch, narr, DAY, True, ("zero-clock",))
    assert speech not in _guard(monkeypatch, speech, DAY, True, ("zero-clock",))
    assert narr not in _guard(monkeypatch, narr, DAY, False, ("zero-clock",))

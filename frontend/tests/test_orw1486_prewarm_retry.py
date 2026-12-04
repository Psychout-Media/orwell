"""ORW-1486: the cast-start failures that were swallowed (prewarm, the season checklist, the cast-start routes) are retried and recorded.
Each class either retries through the shared policy or sits on the persisted retry list with a named cap, and the record says how it
ended. Roles only; every owner is an invented probe."""
import asyncio
import importlib
from pathlib import Path

import pytest
from conftest import _run

from src import log_rings
from src import orwell_prewarm as P
from src import orwell_retry_policy as RP

sc = importlib.import_module("src.orwell_season_checklist")
OWNER = "probe-1486"
FE = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    P.reset(None)
    monkeypatch.setenv("ORWELL_SEASON_START_RETRY_BASE_S", "0.01")
    monkeypatch.setenv("ORWELL_SEASON_START_MAX_ATTEMPTS", "2")
    yield
    P.reset(None)
    for t in list(sc._RETRY_TASKS.values()):
        try:
            t.cancel()
        except RuntimeError:
            pass


def _listed():
    return sorted((f["kind"], f["item"]) for f in RP.open_faults())


def _records(monkeypatch):
    out = []
    real = log_rings.record_soft_failure
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda cls, exc, **k: (out.append((cls, k.get("outcome"))), real(cls, exc, **k)))
    return out


class _Engine:
    def __init__(self, fails=0, res=None):
        self.fails, self.calls = fails, 0
        self.res = res or {"warmed": True, "seed": 7, "house": [], "portraitPrompts": []}

    async def pre_seed_cast(self, user=None):
        self.calls += 1
        if self.calls <= self.fails:
            raise ConnectionError("probe")
        return self.res

    async def pre_seed_next_season(self, user=None, profile=None):
        return await self.pre_seed_cast(user)


class _Authoring:
    def kickoff_authoring(self, cast, user, then=None, on_authored=None, write=None, seed=None):
        if then:
            then()

    def strict_failed(self, user):
        return False


class _NoStage:
    async def run_genesis(self, cast, seed, user):
        return {}

    async def run_identity(self, cast, user, seed=None):
        return 0


def _warm(engine, **kw):
    return _run(P.prewarm_cast(OWNER, engine=engine, authoring=_Authoring(), identity=_NoStage(), genesis=_NoStage(),
                               server_portraits=False, **kw))


# -- PW1: the pre-seed ---------------------------------------------------------------------------------------------------------------

def test_a_pre_seed_that_fails_once_is_retried_and_the_warm_lands(monkeypatch):
    monkeypatch.setattr("src.orwell_house_authoring.run_house", _ok_house, raising=False)
    rec = _records(monkeypatch)
    eng = _Engine(fails=1)
    assert _warm(eng)["warmed"] is True and eng.calls >= 2
    assert ("prewarm:pre-seed", log_rings.OUTCOME_FIXED) in rec
    assert _listed() == []


def test_a_pre_seed_still_failing_is_listed_and_never_blocks_onboarding():
    eng = _Engine(fails=99)
    assert _warm(eng) == {"warmed": False, "count": 0}
    assert eng.calls == 1 + RP.IMMEDIATE_RETRIES + RP.BACKOFF_RETRIES
    assert _listed() == [(P.WARM_KIND, "season")]


async def _ok_house(seed, user):
    return {"accepted": True}


# -- PW2/PW3: the warm retry loop -----------------------------------------------------------------------------------------------------

def test_a_failed_warm_is_listed_and_closed_when_it_lands():
    st = P._state(OWNER)
    st.deps = {"engine": _Engine()}

    async def _go():
        assert P._ensure_retry(OWNER, st)
        st.retry_task.cancel()
    _run(_go())
    assert _listed() == [(P.WARM_KIND, "season")]
    P._warm_landed(OWNER, st)
    assert _listed() == []


def test_the_loop_waits_carry_jitter():
    waits = {round(P._jittered(100.0), 6) for _ in range(20)}
    assert len(waits) > 1 and all(100 * (1 - RP.JITTER_FRACTION) <= w <= 100 * (1 + RP.JITTER_FRACTION) for w in waits)


def test_a_raising_retry_attempt_is_recorded(monkeypatch):
    rec = _records(monkeypatch)
    monkeypatch.setattr(P, "_RETRY_BACKOFF_S", (0.0,))
    st = P._state(OWNER)
    st.seed = 7
    st.author_started = True
    st.author_done.set()

    class _Raise(_Engine):
        async def pre_seed_cast(self, user=None):
            self.calls += 1
            if self.calls == 1:
                raise ConnectionError("probe")
            st.interview_over = True  # end the loop after the recorded failure
            return {"warmed": False}
    st.deps = {"engine": _Raise(), "authoring": _Authoring()}
    monkeypatch.setattr(P, "_warm_failed", lambda u, s: True)

    async def _go():
        st.kick = asyncio.Event()
        await P._retry_loop(OWNER, st)
    _run(_go())
    assert ("prewarm:warm-retry", log_rings.OUTCOME_PENDING) in rec


# -- PW4: the warm stages -------------------------------------------------------------------------------------------------------------

def test_a_raising_stage_is_listed_by_name(monkeypatch):
    async def boom(seed, user):
        raise RuntimeError("probe")
    monkeypatch.setattr("src.orwell_house_authoring.run_house", boom)
    _warm(_Engine())
    assert (P.STAGE_KIND, "house") in _listed()


def test_the_stage_handler_reruns_the_stage_and_drops_it_once_the_season_runs(monkeypatch):
    from src import orwell_engine, orwell_house_authoring
    calls = []

    async def house(seed, user):
        calls.append(seed)
        return {"accepted": True}

    async def gs(user=None):
        return {"started": False}
    monkeypatch.setattr(orwell_house_authoring, "run_house", house)
    monkeypatch.setattr(orwell_engine, "get_game_state", gs)
    monkeypatch.setattr(orwell_engine, "pre_seed_cast", _Engine().pre_seed_cast)
    _run(P._redo_stage(OWNER, "house", {}))
    assert calls == [7]

    async def started(user=None):
        return {"started": True}
    monkeypatch.setattr(orwell_engine, "get_game_state", started)
    with pytest.raises(RP.Obsolete):
        _run(P._redo_stage(OWNER, "house", {}))


# -- PW5: the portrait gate -----------------------------------------------------------------------------------------------------------

def test_a_portrait_gate_that_times_out_lists_the_face():
    st = P._state(OWNER)
    st.author_started = True
    st.prompts = [{"houseguestId": "npc:3", "prompt": "x"}]

    class _Portraits:
        def kickoff_authored_reshoot(self, hid, user):
            raise AssertionError("never shot before its authoring lands")
    async def _go():
        await P.warm_portraits(OWNER, portraits=_Portraits(), timeout=0.01)
        await asyncio.sleep(0.05)
    _run(_go())
    assert (P.PORTRAIT_KIND, "npc:3") in _listed()


# -- PW6: the reset sub-steps ---------------------------------------------------------------------------------------------------------

def test_a_reset_step_that_fails_once_is_retried_and_one_that_keeps_failing_is_recorded_at_its_cap(monkeypatch):
    from src import orwell_portraits, orwell_cast_authoring
    rec = _records(monkeypatch)
    n = {"scrub": 0}

    def flaky(user):
        n["scrub"] += 1
        if n["scrub"] == 1:
            raise OSError("probe")

    def broken(user):
        raise OSError("probe")
    ran = []
    monkeypatch.setattr(orwell_portraits, "scrub_user", flaky)
    monkeypatch.setattr(orwell_cast_authoring, "reset_attempts", broken)
    monkeypatch.setattr(orwell_cast_authoring, "clear_strict_failed", lambda u: ran.append("latch"))
    P.reset_user_season(OWNER)
    assert n["scrub"] == 2 and ran == ["latch"]  # one failing step never stops the others
    assert ("prewarm:reset-scrub-portraits", log_rings.OUTCOME_FIXED) in rec
    assert ("prewarm:reset-reset-attempts", log_rings.OUTCOME_GAVE_UP) in rec
    assert _listed() == []  # never listed: a late re-run would wipe the new season's own state


# -- PW7: the side jobs ---------------------------------------------------------------------------------------------------------------

def test_a_next_season_pre_seed_still_failing_is_listed():
    assert _run(P.warm_next_season(OWNER, engine=_Engine(fails=99), authoring=_Authoring()))["warmed"] is False
    assert _listed() == [(P.NEXT_KIND, "next-season")]


def test_a_producer_buffer_that_does_not_start_is_listed(monkeypatch):
    from src import orwell_pregame_buffer

    def boom(user):
        raise RuntimeError("probe")
    monkeypatch.setattr(orwell_pregame_buffer, "start_producer", boom)
    P._start_pregame_producer(OWNER)
    assert _listed() == [(P.BUFFER_KIND, "producer")]


def test_a_world_capture_still_failing_is_listed(monkeypatch):
    from src import orwell_zeitgeist

    async def nope(user):
        return {"accepted": False}
    monkeypatch.setattr(orwell_zeitgeist, "prefetch_capture", nope)

    async def _go():
        P.start_world_capture(OWNER)
        for _ in range(20):
            await asyncio.sleep(0)
    _run(_go())
    assert P._WORLD[P._key(OWNER)] == "failed"
    assert _listed() == [(P.WORLD_KIND, "season")]


# -- SC2 and the slow tail -------------------------------------------------------------------------------------------------------------

def test_a_step_that_spends_its_attempts_is_listed_for_a_slow_tail(monkeypatch):
    monkeypatch.setattr(sc, "retry_delay", lambda a: 999.0)
    sc.begin_season(OWNER, hold=False)

    async def fail(owner):
        return {"accepted": False, "reason": "llm-failed"}

    async def _go():
        await sc.tracked(OWNER, sc.WORLD_SNAPSHOT, fail, OWNER)
        await sc.tracked(OWNER, sc.WORLD_SNAPSHOT, fail, OWNER)
    _run(_go())
    assert sc.get_record(OWNER)["steps"][sc.WORLD_SNAPSHOT]["status"] == "failed"
    assert _listed() == [(sc.STEP_KIND, sc.WORLD_SNAPSHOT)]


def test_the_tail_reopens_the_step_once_and_passes_when_it_lands(monkeypatch):
    monkeypatch.setattr(sc, "retry_delay", lambda a: 999.0)
    sc.begin_season(OWNER, hold=False)
    kicked = []
    monkeypatch.setattr(sc, "_kick", lambda o, s: kicked.append(s))

    async def fail(owner):
        return {"accepted": False, "reason": "llm-failed"}

    async def ok(owner):
        return {"accepted": True}

    async def _go():
        await sc.tracked(OWNER, sc.WORLD_SNAPSHOT, fail, OWNER)
        await sc.tracked(OWNER, sc.WORLD_SNAPSHOT, fail, OWNER)
        with pytest.raises(RP.RetryFailure):
            await sc._redo_step(OWNER, sc.WORLD_SNAPSHOT, {})
        assert kicked == [sc.WORLD_SNAPSHOT] and sc.get_record(OWNER)["steps"][sc.WORLD_SNAPSHOT]["status"] == "owed"
        await sc.tracked(OWNER, sc.WORLD_SNAPSHOT, ok, OWNER)  # the tail run is allowed past the attempts
        await sc._redo_step(OWNER, sc.WORLD_SNAPSHOT, {})       # done: the worker closes the item
    _run(_go())


def test_the_tail_drops_a_closed_season(monkeypatch):
    sc.begin_season(OWNER, hold=False)
    sc.close(OWNER, "superseded")
    with pytest.raises(RP.Obsolete):
        _run(sc._redo_step(OWNER, sc.WORLD_SNAPSHOT, {}))


def test_a_record_write_that_keeps_failing_is_retried_then_recorded(monkeypatch):
    rec = _records(monkeypatch)
    sc.begin_season(OWNER, hold=False)
    n = {"saves": 0}

    def bad(owners):
        n["saves"] += 1
        raise OSError("probe")
    monkeypatch.setattr(sc, "_save", bad)
    assert sc._update(OWNER, lambda r: None) is False
    assert n["saves"] == sc.RECORD_WRITE_ATTEMPTS
    assert ("season-checklist:update-failed", log_rings.OUTCOME_GAVE_UP) in rec


def test_an_unreachable_engine_at_startup_is_listed_for_a_later_resume(monkeypatch):
    from src import orwell_engine
    monkeypatch.setenv("ORWELL_SEASON_RESUME_ENGINE_TRIES", "1")
    monkeypatch.setenv("ORWELL_SEASON_RESUME_ENGINE_WAIT_S", "0")
    sc.begin_season(OWNER, hold=False)

    async def down(user=None):
        raise ConnectionError("probe")
    monkeypatch.setattr(orwell_engine, "get_game_state", down)
    assert _run(sc.resume_owner(OWNER)) == "engine-unreachable"
    assert (sc.RESUME_KIND, "season") in _listed()


# -- every handler is found by the worker; the routes and the finalize list what they swallowed ----------------------------------------

def test_every_kind_has_a_handler_and_its_module_is_imported_by_the_worker():
    for kind in (P.WARM_KIND, P.STAGE_KIND, P.WORLD_KIND, P.BUFFER_KIND, P.NEXT_KIND, P.PORTRAIT_KIND, sc.STEP_KIND, sc.RESUME_KIND):
        assert kind in RP._HANDLERS, kind
    assert {"src.orwell_prewarm", "src.orwell_season_checklist"} <= set(RP.HANDLER_MODULES)


@pytest.mark.parametrize("path,needle,count", [
    ("routes/orwell_routes.py", 'orwell_prewarm.defer("route-prewarm-cast"', 1),
    ("routes/orwell_routes.py", 'orwell_prewarm.defer("route-warm-portraits"', 1),
    ("routes/orwell_routes.py", 'orwell_prewarm.defer("route-prewarm-next-season"', 1),
    ("routes/orwell_routes.py", 'orwell_prewarm.defer("roster-portrait-kick"', 1),
    ("routes/orwell_routes.py", '_defer_unauthored(user, cards, "roster-authoring-kick", e)', 1),
    ("routes/orwell_routes.py", 'orwell_prewarm.defer("new-season-portraits"', 2),
    ("routes/orwell_routes.py", 'orwell_prewarm.defer("lever-portraits"', 1),
    ("src/tool_implementations.py", '_list_owed_cast_work(owner, "finalize-portraits", _e1486)', 5),
    ("src/tool_implementations.py", '_list_owed_cast_work(owner, "finalize-authoring", _e1486, warm=True)', 1),
])
def test_the_route_and_finalize_swallows_list_their_work(path, needle, count):
    assert (FE / path).read_text().count(needle) == count


def test_the_listed_payloads_carry_no_text():
    _warm(_Engine(fails=99))
    assert all(not it["payload"] for it in RP._load().values())

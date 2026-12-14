"""ORW-1601 - a provider-wide refusal (HTTP 402 out of credit, 401 refused key) trips a provider breaker instead of
spending every houseguest's per-season authoring budget, and the houseguests it stopped are re-authored once the provider
answers again, with no restart.

The live path: the REAL resolved authoring fn over a stub stream that answers `event: error` frames with status 402 for
the first N calls and a complete profile after, driven through `run_authoring` against a fake engine. Roles only."""
import asyncio
import json

import pytest

import src.endpoint_resolver as er
from src import llm_core as lc
from src import log_rings
from src import orwell_cast_authoring as A
from src import orwell_provider_breaker as PB
from src import orwell_retry_policy as RP

_URL = "https://provider.example/v1/chat/completions"
_402 = 'event: error\ndata: {"status": 402, "text": "Insufficient Balance", "error_type": "insufficient_balance_error"}\n\n'
_N = 15

_PROFILE = {
    "biography": "A blunt welder who came up the hard way. Friends call this houseguest loyal to a fault, and rivals call it stubborn.",
    "vocation": "welder",
    "physicalCharacteristics": {
        "heightBuild": "stocky and powerful", "skinTone": "warm tan complexion", "hair": "a close-cropped fade",
        "facialFeatures": "a square jaw", "distinguishingMark": "a wrist tattoo", "ageLook": "settled, thirties",
        "style": "sturdy workwear",
    },
    "secrets": ["is in real financial trouble", "recognized another houseguest from before"],
    "trueGoals": ["reach the end quietly", "build one secret final two"],
    "weakness": "is too loyal once committed",
}


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


@pytest.fixture
def clock(monkeypatch):
    """The breaker's clock and the recovery loop's wait: a wait moves the fake clock (no wall-clock time)."""
    c = {"t": 1000.0, "waits": []}
    monkeypatch.setattr(PB, "_now", lambda: c["t"])

    async def fake_sleep(s):
        c["waits"].append(s)
        c["t"] += s
        await asyncio.sleep(0)
    monkeypatch.setattr(PB, "sleep", fake_sleep)
    return c


@pytest.fixture
def house(monkeypatch, tmp_path):
    """A fake engine: a started game with the cast, record_cast_profile marks a card authored, the roster reads it back."""
    monkeypatch.setattr(RP, "RETRY_LIST_PATH", tmp_path / "orwell_retry_list.json")
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda *a, **k: None)
    cast = [{"id": f"npc:{i}", "name": f"Houseguest {chr(65 + i)}"} for i in range(_N)]
    authored: set = set()
    from src import orwell_engine
    import routes.orwell_routes as rr
    import src.orwell_portraits as P

    async def pc(owner):
        return {"started": True, "house": cast, "unarrivedCount": 0, "total": len(cast)}

    async def record(profile, user=None):
        authored.add(profile["houseguestId"])
        return {"accepted": True}

    async def look(h, fields, user=None):
        return {"accepted": True}
    monkeypatch.setattr(A, "pipeline_cast_for", pc)
    monkeypatch.setattr(orwell_engine, "record_cast_profile", record)
    monkeypatch.setattr(orwell_engine, "record_look_extras", look)
    monkeypatch.setattr(rr, "roster_cards", lambda st, o: [{"id": c["id"], "status": "active", "authored": c["id"] in authored} for c in cast])
    monkeypatch.setattr(P, "kickoff_authored_reshoot", lambda h, u: None)
    return {"cast": cast, "authored": authored}


@pytest.fixture
def provider(monkeypatch):
    """The real resolved fn over a stub stream: 402 frames for the first `refuse` calls, then a complete profile."""
    monkeypatch.setattr(er, "resolve_endpoint", lambda prefix, owner=None: (_URL, "stub-chat-model", {}))
    monkeypatch.setattr(er, "resolve_utility_fallback_candidates", lambda owner=None: [])
    monkeypatch.setattr(er, "_resolve_fallback_candidates", lambda key, owner=None: [])
    p = {"refuse": 0, "calls": 0, "refused": 0, "answered": 0}

    async def fake(candidates, messages, **kw):
        p["calls"] += 1
        if p["refused"] < p["refuse"]:
            p["refused"] += 1
            yield _402
            yield "data: " + json.dumps({"type": "finish", "reason": "stop"}) + "\n\n"
            return
        p["answered"] += 1
        yield "data: " + json.dumps({"delta": json.dumps(_PROFILE)}) + "\n\n"
        yield "data: " + json.dumps({"type": "finish", "reason": "stop"}) + "\n\n"
    monkeypatch.setattr(lc, "stream_llm_with_fallback", fake)
    return p


def test_a_402_burst_is_not_charged_and_the_cast_is_reauthored_when_the_provider_answers(clock, house, provider):
    # The burst outlasts every houseguest's whole season budget (the 12-12 shape): before ORW-1601 the whole cast gave up here.
    # The burst outlasts a houseguest's whole season budget several times over. Every refusal after the breaker opens costs one recovery cycle (a full author_cast over the parked cast),
    # so the count is kept just past what proves the point (a charged refusal would show in `attempts_spent` at once): ~18 cycles, not ~95, whatever the runner's speed.
    provider["refuse"] = A._ATTEMPT_CAP * 3 + 5

    async def main():
        written = await A.run_authoring(house["cast"], "u")
        spent_after_burst = A.attempts_spent("u")
        assert spent_after_burst == {}, f"a provider-wide 402 was charged to houseguests: {spent_after_burst}"
        parked = A.provider_parked("u")
        task = A._PROVIDER_RECOVERY_TASK
        assert task is not None
        await asyncio.wait_for(task, timeout=150)  # ~95 recovery cycles (one refused probe each) of real work; a loaded CI runner took over 30 s for them (the suite cap is 300 s)
        return written, spent_after_burst, parked

    written, spent_after_burst, parked = _run(main())
    # The 402s spent nothing: the ledger is untouched by them (before ORW-1601 every houseguest's cap went here).
    assert spent_after_burst == {}, f"a provider-wide 402 was charged to houseguests: {spent_after_burst}"
    assert A.giveups("u") == []
    assert written == 0 and len(parked) == _N
    # Authoring waited on the breaker, with growing waits, and made only one probe call per wait.
    probe_waits = [w for w in clock["waits"] if w >= PB.BASE_WAIT_S]
    assert len(probe_waits) >= 5 and all(b > a for a, b in zip(probe_waits[:5], probe_waits[1:5])), clock["waits"][:8]
    assert all(b >= a for a, b in zip(probe_waits, probe_waits[1:])) and max(probe_waits) <= PB.CAP_WAIT_S
    # The provider answered again: every houseguest is authored, with no restart and no new season.
    assert house["authored"] == {c["id"] for c in house["cast"]}
    assert A.provider_parked("u") == [] and not PB.is_open("u")
    # Only the calls the provider answered are in the ledger: one authoring call per houseguest.
    assert A.attempts_spent("u") == {c["id"]: 1 for c in house["cast"]}


def test_a_402_burst_does_not_hammer_the_provider(clock, house, provider):
    provider["refuse"] = 10 ** 6  # never comes back

    async def main():
        await A.run_authoring(house["cast"], "u")
        return provider["calls"]
    calls = _run(main())
    # Once the breaker is open no further call goes out: at most the calls already in flight when it tripped, plus one
    # probe per elapsed breaker wait (the fake clock moves only when the recovery loop waits).
    probes = len([w for w in clock["waits"] if w >= PB.BASE_WAIT_S])
    assert calls <= A.author_concurrency() + probes, (calls, clock["waits"])
    assert A.attempts_spent("u") == {}


def test_a_failed_request_is_still_charged_to_the_houseguest():
    """A per-request failure (an empty body) is the houseguest's: the M1-10 cap still binds it; only an account-wide refusal is exempt."""
    calls = {"n": 0}

    async def llm(messages):
        calls["n"] += 1
        return ""

    async def never(p):  # pragma: no cover
        raise AssertionError

    _run(A.author_cast([{"id": "npc:1"}], llm, never, user="u"))
    assert A.attempts_spent("u").get("npc:1", 0) == calls["n"] > 0
    assert not PB.is_open("u")


def test_a_401_trips_the_breaker_and_pages(monkeypatch):
    pages = []
    from src import orwell_alert_push
    monkeypatch.setattr(orwell_alert_push, "alert", lambda *a: pages.append(a))
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda *a, **k: None)

    class E(Exception):
        status_code = 401

    async def llm(messages):
        raise E("unauthorized")

    async def never(p):  # pragma: no cover
        raise AssertionError

    _run(A.author_cast([{"id": "npc:1"}, {"id": "npc:2"}], llm, never, user="u"))
    assert PB.is_open("u") and A.attempts_spent("u") == {}
    assert len(pages) == 1 and pages[0][1] == "auth-refused"


def test_provider_wide_status_reads_the_error_frame():
    e = A._error_frame_exc(_402)
    assert str(e) == "provider-error-frame" and PB.provider_wide_status(e) == 402
    assert PB.provider_wide_status(A._error_frame_exc('event: error\ndata: {"status": 503, "text": "overloaded"}\n\n')) is None
    assert PB.provider_wide_status(RuntimeError("boom")) is None
    assert PB.provider_wide_status(RuntimeError("HTTP 402: Insufficient Balance")) == 402


def test_the_breaker_waits_grow_and_one_probe_goes_out(clock):
    PB.trip("u", 402)
    assert PB.allow("u") is False and PB.until_probe("u") == PB.BASE_WAIT_S
    clock["t"] += PB.BASE_WAIT_S
    assert PB.allow("u") is True and PB.allow("u") is False  # one probe; the rest wait
    PB.trip("u", 402)  # the probe was refused
    assert PB.until_probe("u") == PB.wait_s(2) > PB.BASE_WAIT_S
    clock["t"] += PB.wait_s(2)
    assert PB.allow("u") is True
    PB.ok("u")
    assert not PB.is_open("u") and PB.allow("u") is True


def test_the_admin_credit_snapshot_names_the_paused_authoring(clock):
    from src import orwell_provider_credit
    PB.trip("u", 402)
    snap = orwell_provider_credit.snapshot()
    assert snap["authoringPaused"][0]["status"] == 402
    assert "cast authoring paused" in snap["summary"]


def test_the_admin_reauthor_lever_clears_the_spent_budget():
    """The /ops/reauthor-cast lever is an explicit act: it clears the spent in-memory cap of the cards it re-authors."""
    import inspect
    import routes.admin_health_routes as ahr
    src = inspect.getsource(ahr)
    lever = src[src.index('"/ops/reauthor-cast"'):src.index('"/ops/release-season-hold"')]
    assert "reset_attempts_for" in lever


def test_a_stale_authoring_claim_does_not_hold_the_recovery_loop(clock, house, provider):
    """A claim a run never released (past the TTL) must not keep a parked houseguest 'busy' for ever: the loop would spin on its short wait and never re-author them."""
    import time
    provider["refuse"] = 8
    A._AUTHORING_INFLIGHT["u"] = {c["id"]: time.time() - A._AUTHORING_CLAIM_TTL_S - 5 for c in house["cast"]}

    async def main():
        await A.run_authoring(house["cast"], "u")
        task = A._PROVIDER_RECOVERY_TASK
        if task is not None:
            await asyncio.wait_for(task, timeout=30)
    _run(main())
    assert house["authored"] == {c["id"] for c in house["cast"]}
    assert A.provider_parked("u") == []

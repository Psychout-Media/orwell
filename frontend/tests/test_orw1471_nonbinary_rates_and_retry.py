"""ORW-1471: the identity prompt gives the model the real nonbinary rates (not an allowance), and the identity model call retries
with backoff, bounded by named constants, before the engine's deal stands, with the record saying which thing happened.

No live model: the injected ``llm_fn`` / ``write_fn`` fakes the module was designed for, and an injected sleep and clock."""
import asyncio
import importlib

import pytest

from src import orwell_cast_identity as I

ep = importlib.import_module("src.enrichment_policy")


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


_CAST = [
    {"id": "npc:1", "name": "Houseguest One", "age": 27, "vocation": "nurse", "hometown": "Phoenix, AZ"},
    {"id": "npc:2", "name": "Houseguest Two", "age": 41, "vocation": "contractor", "hometown": "Tampa, FL"},
]
_GOOD = '{"npc:1": {"ethnicity": "Mexican American"}}'


class _Sleeps:
    def __init__(self):
        self.waits = []

    async def __call__(self, seconds):
        self.waits.append(seconds)


async def _write_ok(_facets):
    return {"accepted": True, "applied": 1}


# ── the prompt ────────────────────────────────────────────────────────────────

def test_prompt_gives_the_rates_not_an_allowance():
    system = I.build_identity_messages(_CAST)[0]["content"]
    assert "at most one nonbinary houseguest" not in system  # the old allowance, which the model read as a target
    assert "MOST CASTS HAVE NONE" in system
    assert "3% of adults under 30" in system
    assert "1.6%" in system and "0.3%" in system
    assert "3 casts in 10" in system
    assert "Pew Research Center" in system
    assert "engine makes the final call" in system


def test_prompt_rates_are_the_named_constants():
    assert (I._NONBINARY_PCT_UNDER_30, I._NONBINARY_OR_TRANS_PCT_30_TO_49_UPPER_BOUND, I._NONBINARY_OR_TRANS_PCT_50_PLUS_UPPER_BOUND) == (3.0, 1.6, 0.3)


# ── the retry ─────────────────────────────────────────────────────────────────

def test_a_model_call_that_fails_twice_then_works_is_applied_on_the_third_attempt():
    calls = []

    async def llm(_m):
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("503")
        return _GOOD

    sleeps = _Sleeps()
    res = _run(I.seed_cast_identity(_CAST, llm, _write_ok, sleep=sleeps))
    assert (res.applied, res.outcome, res.attempts) == (1, "applied", 3)
    assert sleeps.waits == [2.0, 4.0]  # the named base, then base * factor


def test_a_model_call_that_always_fails_is_tried_the_bounded_number_of_times_and_says_so():
    calls = []

    async def llm(_m):
        calls.append(1)
        raise RuntimeError("model down")

    sleeps = _Sleeps()
    res = _run(I.seed_cast_identity(_CAST, llm, _write_ok, sleep=sleeps))
    assert (res.applied, res.outcome, res.attempts) == (0, "model-call-failed", I._IDENTITY_MAX_ATTEMPTS)
    assert len(calls) == I._IDENTITY_MAX_ATTEMPTS
    assert "model down" in res.detail
    assert len(sleeps.waits) == I._IDENTITY_MAX_ATTEMPTS - 1


def test_an_unusable_reply_is_retried_and_named_as_such():
    async def llm(_m):
        return "the model rambled, no json"

    res = _run(I.seed_cast_identity(_CAST, llm, _write_ok, sleep=_Sleeps()))
    assert (res.applied, res.outcome, res.attempts) == (0, "model-reply-unusable", I._IDENTITY_MAX_ATTEMPTS)


def test_a_refused_or_failed_write_back_is_not_retried():
    calls = []

    async def llm(_m):
        calls.append(1)
        return _GOOD

    async def refused(_f):
        return {"accepted": False, "reason": "no cast to fold identity onto"}

    async def boom(_f):
        raise RuntimeError("engine down")

    sleeps = _Sleeps()
    r1 = _run(I.seed_cast_identity(_CAST, llm, refused, sleep=sleeps))
    r2 = _run(I.seed_cast_identity(_CAST, llm, boom, sleep=sleeps))
    assert (r1.outcome, r1.attempts) == ("write-back-refused", 1)
    assert (r2.outcome, r2.attempts) == ("write-back-failed", 1)
    assert len(calls) == 2 and sleeps.waits == []


def test_no_new_attempt_starts_once_the_retry_window_has_passed():
    now = [0.0]

    async def llm(_m):
        now[0] += I._IDENTITY_RETRY_WINDOW_S  # the call itself used the whole window
        raise RuntimeError("slow and failing")

    res = _run(I.seed_cast_identity(_CAST, llm, _write_ok, sleep=_Sleeps(), clock=lambda: now[0]))
    assert (res.outcome, res.attempts) == ("model-call-failed", 1)


def test_the_retry_budget_sits_inside_the_create_time_backstop():
    waits = sum(I._backoff_s(n) for n in range(1, I._IDENTITY_MAX_ATTEMPTS))
    assert waits <= I._IDENTITY_RETRY_WINDOW_S < 90.0  # tool_implementations._GENESIS_WALL_CLOCK_BACKSTOP_S
    assert all(I._backoff_s(n) <= I._IDENTITY_BACKOFF_CAP_S for n in range(1, 10))


def test_cancellation_is_never_swallowed_by_the_retry():
    async def llm(_m):
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        _run(I.seed_cast_identity(_CAST, llm, _write_ok, sleep=_Sleeps()))


# ── the record says which happened ────────────────────────────────────────────

def _install(monkeypatch, llm, write):
    ca = importlib.import_module("src.orwell_cast_authoring")

    async def resolve(_owner):
        return llm

    monkeypatch.setattr(ca, "_resolve_llm_fn", resolve)
    monkeypatch.setattr(I, "_IDENTITY_BACKOFF_BASE_S", 0.0)  # the retries, without the waiting
    I._APPLIED.clear()
    return write


def test_strict_record_names_the_failed_model_call_and_the_attempts(monkeypatch):
    monkeypatch.setenv("ORWELL_ENRICHMENT_POLICY", "strict")

    async def llm(_m):
        raise RuntimeError("503 upstream")

    ep.clear_failures("nina")
    write = _install(monkeypatch, llm, _write_ok)
    assert _run(I.run_identity(_CAST, "nina", write=write)) == 0
    rows = ep.failures("nina")
    assert rows and rows[0]["callClass"] == "cast-identity"
    assert "model-call-failed after 3 model call(s)" in rows[0]["reason"]
    assert "503 upstream" in rows[0].get("detail", "")
    assert "engine's deal stands" in rows[0].get("detail", "")


def test_soft_record_names_the_unusable_reply_and_is_corrected_by_the_engine_deal(monkeypatch):
    monkeypatch.setenv("ORWELL_ENRICHMENT_POLICY", "soft")

    async def llm(_m):
        return "no json here"

    seen = []
    log_rings = importlib.import_module("src.log_rings")
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda cls, exc, **kw: seen.append((cls, exc, kw)))
    ep.clear_failures("sam")
    write = _install(monkeypatch, llm, _write_ok)
    assert _run(I.run_identity(_CAST, "sam", write=write)) == 0
    assert ep.failures("sam") == []  # the soft policy still writes no enrichment-ledger row
    assert len(seen) == 1
    cls, _exc, kw = seen[0]
    # ORW-1477: the soft record is the shared policy's: an OPEN fault (retry pending, on the persisted list), the engine's floor stands meanwhile; "engine-deal-stands" is retired
    assert cls == "cast-identity:run" and "model-reply-unusable" in str(_exc)
    assert kw["corrected"] == "engine-identity-floor" and kw["outcome"] == "substitute-in-place-retry-pending" and kw["user"] == "sam"


def test_a_success_after_a_retry_records_no_failure(monkeypatch):
    monkeypatch.setenv("ORWELL_ENRICHMENT_POLICY", "strict")
    calls = []

    async def llm(_m):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("blip")
        return _GOOD

    ep.clear_failures("tess")
    write = _install(monkeypatch, llm, _write_ok)
    assert _run(I.run_identity(_CAST, "tess", write=write)) == 1
    assert ep.failures("tess") == []


def test_the_result_is_still_a_plain_count_and_a_stand_in_that_returns_one_is_recorded_as_unknown(monkeypatch):
    res = I.IdentityResult(3, "applied", 1)
    assert res == 3 and isinstance(res, int) and res.applied == 3 and res.outcome == "applied"
    monkeypatch.setenv("ORWELL_ENRICHMENT_POLICY", "strict")
    ep.clear_failures("una")
    _install(monkeypatch, lambda _m: None, _write_ok)

    async def zero(_cast, _llm, _write, _seed):
        return 0  # an injected stand-in with the old signature and a plain count

    monkeypatch.setattr(I, "seed_cast_identity", zero)
    assert _run(I.run_identity(_CAST, "una", write=_write_ok)) == 0
    assert "unknown after 0 model call(s)" in ep.failures("una")[0]["reason"]

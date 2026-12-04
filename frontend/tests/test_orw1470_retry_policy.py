"""ORW-1470 - the shared casting failure policy: retry until right, a persisted retry list, an explicit outcome on the record, and the
open faults on the admin page and the doctor.

Kevin, 2026-12-04: "If something fails it doesn't fail and avoid. It must fail and retry." Every probe string here is generic (machine
words and ids), never cast material.
"""
import importlib
import json
import shutil
import subprocess
import time
from pathlib import Path

import httpx
import pytest
from conftest import _run
from fastapi import FastAPI

rp = importlib.import_module("src.orwell_retry_policy")
log_rings = importlib.import_module("src.log_rings")
ahr = importlib.import_module("routes.admin_health_routes")

ROOT = Path(__file__).resolve().parents[2]
DOCTOR = (ROOT / "deploy" / "orwell-doctor.sh").read_text()
OWNER = "retry-owner"


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(rp, "RETRY_LIST_PATH", tmp_path / "orwell_retry_list.json")
    rp._ACTIVE.clear()
    saved = dict(rp._HANDLERS)
    rp._HANDLERS.clear()
    yield
    rp._HANDLERS.clear()
    rp._HANDLERS.update(saved)


class Clock:
    """A fake clock whose sleep advances it: the waits cost no real time."""
    def __init__(self):
        self.t = 0.0
        self.sleeps = []

    def now(self):
        return self.t

    async def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


def _soft_failures(monkeypatch):
    seen = []
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda cls, exc, **kw: seen.append((cls, str(exc), kw)))
    return seen


def _go(calls, **kw):
    """Run run_with_retry over a scripted list of results (an Exception instance is raised; the note each call got is kept)."""
    notes = []
    clock = Clock()
    script = list(calls)

    async def call(note):
        notes.append(note)
        r = script.pop(0) if script else None
        if isinstance(r, BaseException):
            raise r
        return r
    out = _run(rp.run_with_retry(call, sleep=clock.sleep, clock=clock.now, rng=lambda: 0.5, **kw))
    return out, notes, clock


# -- the inline helper ---------------------------------------------------------------------------------------------------------

def test_a_first_try_success_records_nothing(monkeypatch):
    seen = _soft_failures(monkeypatch)
    out, notes, _ = _go(["ok"], step="cast-gate:probe", owner=OWNER, item="npc-1")
    assert out.ok and out.value == "ok" and out.attempts == 1 and notes == [None] and out.outcome is None and seen == []


def test_a_failure_is_retried_at_once_with_a_note_that_names_it_and_the_record_says_fixed(monkeypatch):
    seen = _soft_failures(monkeypatch)
    out, notes, clock = _go([RuntimeError("model said no"), "right"], step="cast-gate:probe", owner=OWNER, item="npc-1")
    assert out.ok and out.value == "right" and out.attempts == 2 and clock.sleeps == []  # the first retry waits for nothing
    assert notes[0] is None and "raised:runtimeerror" in notes[1] and "model said no" not in notes[1]  # the failure is named; the message text never travels
    assert out.outcome == log_rings.OUTCOME_FIXED
    (cls, why, kw), = seen
    assert cls == "cast-gate:probe" and kw["outcome"] == log_rings.OUTCOME_FIXED and kw["item"] == "npc-1" and kw["user"] == OWNER


def test_a_check_failure_counts_and_none_is_a_failure(monkeypatch):
    _soft_failures(monkeypatch)
    out, notes, _ = _go([None, "bad", "good"], step="s", check=lambda v: "too-short" if v == "bad" else None)
    assert out.ok and out.value == "good" and out.attempts == 3
    assert "no-answer" in notes[1] and "too-short" in notes[2]


def test_the_waits_grow_are_capped_and_jittered(monkeypatch):
    _soft_failures(monkeypatch)
    monkeypatch.setattr(rp, "BACKOFF_BASE_S", 2.0)
    monkeypatch.setattr(rp, "BACKOFF_FACTOR", 3.0)
    monkeypatch.setattr(rp, "BACKOFF_CAP_S", 5.0)
    assert rp.backoff_wait_s(1, rng=lambda: 0.5) == 2.0 and rp.backoff_wait_s(2, rng=lambda: 0.5) == 5.0  # 6.0 capped to 5.0
    assert rp.backoff_wait_s(1, rng=lambda: 0.0) < 2.0 < rp.backoff_wait_s(1, rng=lambda: 1.0)  # the jitter spreads it either side
    assert rp.list_wait_s(0, rng=lambda: 0.5) == rp.LIST_BASE_S and rp.list_wait_s(99, rng=lambda: 0.5) == rp.LIST_CAP_S


def test_the_inline_phase_never_runs_past_its_budget(monkeypatch):
    seen = _soft_failures(monkeypatch)
    out, notes, clock = _go([RuntimeError("x")] * 10, step="s", budget_s=3.0, immediate_retries=1, backoff_retries=5)
    assert not out.ok and clock.t <= 3.0 and out.attempts < 7  # the second wait (6 s) would pass the budget, so it stops there
    # Changed on purpose (ORW-1470): with no retry list behind the step, "gave-up-at-cap" would be wrong (there is no cap and no list item to stay open),
    # so the exhausted inline phase records an uncorrected soft failure with no outcome; a step that must stay open passes a Defer.
    assert out.outcome is None and seen[0][2].get("outcome") is None and seen[0][2].get("corrected") is None


def test_still_failing_with_a_defer_lists_the_item_and_says_pending(monkeypatch):
    seen = _soft_failures(monkeypatch)
    d = rp.Defer(kind="probe-kind", owner=OWNER, item="npc-9", payload={"n": 1}, substitute="seeded-probe")
    out, notes, _ = _go([RuntimeError("x")] * 6, step="cast-gate:probe", owner=OWNER, item="npc-9", defer=d)
    assert not out.ok and out.deferred and out.outcome == log_rings.OUTCOME_PENDING
    assert seen[0][2]["corrected"] == "seeded-probe" and seen[0][2]["outcome"] == log_rings.OUTCOME_PENDING
    (f,) = rp.open_faults()
    assert (f["kind"], f["owner"], f["item"], f["status"], f["outcome"]) == ("probe-kind", OWNER, "npc-9", "pending", log_rings.OUTCOME_PENDING)


def test_cancellation_is_not_swallowed(monkeypatch):
    import asyncio
    _soft_failures(monkeypatch)

    async def call(note):
        raise asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        _run(rp.run_with_retry(call, step="s"))


# -- the persisted list and its worker ----------------------------------------------------------------------------------------

def test_the_list_survives_a_restart_and_a_corrupt_file_reads_empty(tmp_path):
    assert rp.enqueue("k", OWNER, "a", payload={"x": 1}, now=1000.0)
    on_disk = json.loads(rp.RETRY_LIST_PATH.read_text())
    assert list(on_disk["items"].values())[0]["payload"] == {"x": 1}  # a plain file: a new process reads the same list
    assert [f["item"] for f in rp.open_faults(now=1010.0)] == ["a"]
    rp.RETRY_LIST_PATH.write_text("{ not json")
    assert rp.open_faults() == []


def test_the_worker_redoes_a_due_item_and_closes_it_when_it_is_right(monkeypatch):
    seen = _soft_failures(monkeypatch)
    done = []

    async def handler(owner, item, payload):
        done.append((owner, item, payload))
    rp.register_handler("k", handler)
    rp.enqueue("k", OWNER, "a", payload={"n": 2}, delay_s=60, now=1000.0)
    assert _run(rp.drain_once(now=1010.0)) == {}  # not due yet: nothing is redone early
    res = _run(rp.drain_once(now=1061.0))
    assert list(res.values()) == ["fixed"] and done == [(OWNER, "a", {"n": 2})] and rp.open_faults() == []
    assert seen[-1][2]["outcome"] == log_rings.OUTCOME_FIXED and seen[-1][2]["item"] == "a"


def test_a_failing_item_backs_off_then_gives_up_at_the_cap_and_stays_open(monkeypatch):
    seen = _soft_failures(monkeypatch)
    monkeypatch.setattr(rp, "LIST_MAX_ATTEMPTS", 3)
    monkeypatch.setattr(rp, "LIST_BASE_S", 10.0)
    monkeypatch.setattr(rp, "JITTER_FRACTION", 0.0)
    calls = []

    async def handler(owner, item, payload):
        calls.append(item)
        raise RuntimeError("still no")
    rp.register_handler("k", handler)
    rp.enqueue("k", OWNER, "a", delay_s=0, now=0.0)
    t, waits = 0.0, []
    for _ in range(6):
        res = _run(rp.drain_once(now=t))
        f = rp.open_faults(now=t)[0]
        if f["status"] == "gave-up":
            break
        waits.append(f["nextInS"])
        t += f["nextInS"]
    assert len(calls) == 3 and waits == [30, 90]  # 10 s x 3^n after each failed attempt; the third attempt reaches the cap
    f = rp.open_faults(now=t)[0]
    assert f["status"] == "gave-up" and f["outcome"] == log_rings.OUTCOME_GAVE_UP and f["nextInS"] is None and f["attempts"] == 3
    assert seen[-1][2]["outcome"] == log_rings.OUTCOME_GAVE_UP
    assert _run(rp.drain_once(now=t + 99999)) == {}  # a gave-up item is not redone again by itself, and it is still open


def test_an_obsolete_item_is_dropped_and_a_missing_handler_leaves_it_listed(monkeypatch):
    _soft_failures(monkeypatch)

    async def gone(owner, item, payload):
        raise rp.Obsolete()
    rp.register_handler("gone", gone)
    rp.enqueue("gone", OWNER, "a", delay_s=0, now=0.0)
    rp.enqueue("nobody", OWNER, "b", delay_s=0, now=0.0)
    res = _run(rp.drain_once(now=1.0))
    assert sorted(res.values()) == ["dropped", "no-handler"]
    assert [f["item"] for f in rp.open_faults()] == ["b"]  # an item nobody can redo stays visible, never vanishes


def test_one_pass_redoes_at_most_a_batch(monkeypatch):
    _soft_failures(monkeypatch)
    monkeypatch.setattr(rp, "WORKER_BATCH", 2)

    async def ok(owner, item, payload):
        return None
    rp.register_handler("k", ok)
    for i in range(5):
        rp.enqueue("k", OWNER, "i%d" % i, delay_s=0, now=float(i))
    assert len(_run(rp.drain_once(now=10.0))) == 2 and len(rp.open_faults()) == 3


def test_resolve_closes_an_item_the_real_step_finished_by_another_route():
    rp.enqueue("k", OWNER, "a", now=0.0)
    assert rp.resolve("k", OWNER, "a") is True and rp.resolve("k", OWNER, "a") is False and rp.open_faults() == []


# -- the record's outcome ------------------------------------------------------------------------------------------------------

def test_the_recorder_stamps_an_outcome_and_an_item_and_old_callers_are_unchanged():
    log_rings.OVERSEER.clear() if hasattr(log_rings.OVERSEER, "clear") else None
    log_rings.record_soft_failure("cast-gate:probe-a", "boom", corrected="seeded-x", user="u1")
    log_rings.record_soft_failure("cast-gate:probe-b", "boom", corrected="seeded-x", outcome=log_rings.OUTCOME_PENDING, user="u1", item="npc-3")
    log_rings.record_soft_failure("cast-gate:probe-c", "boom", corrected="seeded-x", outcome="made-up", user="u1")
    _, lines = log_rings.OVERSEER.since(0, limit=500)
    by = {e["kind"]: e for e in lines if str(e.get("kind", "")).startswith("cast-gate:probe-")}
    assert "outcome" not in by["cast-gate:probe-a"] and "item" not in by["cast-gate:probe-a"]
    assert by["cast-gate:probe-a"]["diagnosis"].endswith("[auto-corrected by seeded-x]")  # the old format, byte for byte
    assert by["cast-gate:probe-b"]["outcome"] == log_rings.OUTCOME_PENDING and by["cast-gate:probe-b"]["item"] == "npc-3"
    assert "auto-corrected by seeded-x; substitute-in-place-retry-pending" in by["cast-gate:probe-b"]["diagnosis"]
    assert "outcome" not in by["cast-gate:probe-c"]  # an unknown outcome is ignored, never raised


def test_the_rollup_tallies_outcomes_only_for_a_class_that_stamped_one():
    u = "rollup-user-1470"
    log_rings.record_soft_failure("cast-gate:tally-a", "x", corrected="c", user=u)
    log_rings.record_soft_failure("cast-gate:tally-b", "x", corrected="c", outcome=log_rings.OUTCOME_GAVE_UP, user=u, item="npc-1")
    log_rings.record_soft_failure("cast-gate:tally-b", "x", corrected="c", outcome=log_rings.OUTCOME_FIXED, user=u, item="npc-2")
    g = ahr._compute_health_rollup(user=u)["guards"]
    assert "gaveUp" not in g["cast-gate:tally-a"] and "retryPending" not in g["cast-gate:tally-a"]
    assert g["cast-gate:tally-b"]["gaveUp"] == 1 and g["cast-gate:tally-b"]["retriedFixed"] == 1 and g["cast-gate:tally-b"]["failed"] == 2


# -- the admin page, the alarm, the doctor -----------------------------------------------------------------------------------

def test_open_faults_raise_a_red_alarm_that_names_the_items():
    faults = {"faults": [{"kind": "photo-brief", "item": "npc-4", "status": "pending", "attempts": 1},
                         {"kind": "gate-rewrite", "item": "npc-5", "status": "gave-up", "attempts": 8}]}
    (a,) = [x for x in ahr._compute_alarms({"guards": {}, "llm": {}, "tools": {}}, cast_faults=faults) if x["code"] == "cast-open-faults"]
    assert a["severity"] == "red" and a["count"] == 2
    assert "photo-brief:npc-4 (pending, 1 retry)" in a["detail"] and "gate-rewrite:npc-5 (gave-up, 8 retries)" in a["detail"]
    assert "1 gave up at the retry cap" in a["detail"]
    assert not [x for x in ahr._compute_alarms({"guards": {}, "llm": {}, "tools": {}}, cast_faults={"faults": []}) if x["code"] == "cast-open-faults"]


def _client(app, host):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=(host, 5000)), base_url="http://probe")


def test_the_endpoint_answers_direct_loopback_only_then_admin(monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "true")
    rp.enqueue("k", OWNER, "a", now=time.time())
    app = FastAPI()
    app.include_router(ahr.setup_admin_health_routes())

    async def go():
        async with _client(app, "127.0.0.1") as c:
            ok = await c.get("/api/admin/cast-open-faults")
        async with _client(app, "127.0.0.1") as c:
            proxied = await c.get("/api/admin/cast-open-faults", headers={"X-Forwarded-For": "203.0.113.9"})
        async with _client(app, "203.0.113.9") as c:
            remote = await c.get("/api/admin/cast-open-faults")
        return ok, proxied, remote
    ok, proxied, remote = _run(go())
    assert ok.status_code == 200 and ok.json()["faults"][0]["item"] == "a"
    assert proxied.status_code in (401, 403) and remote.status_code in (401, 403)


def test_the_route_is_login_exempt_and_the_worker_starts_with_the_app():
    app_src = (ROOT / "frontend" / "app.py").read_text()
    assert '"/api/admin/cast-open-faults"' in app_src and "orwell_retry_policy.start_worker()" in app_src


needs_bash = pytest.mark.skipif(shutil.which("bash") is None or shutil.which("python3") is None, reason="bash and python3 are needed")


def _doctor(payload):
    src = DOCTOR[DOCTOR.index("SEASON_HOLD_FAILS=0"):DOCTOR.index("diagnose() {")]
    script = ("FE_BASE=http://127.0.0.1:1\nDEGRADED_REASONS=()\n"
              "pass() { echo \"ok $*\"; }; warn() { echo \"warn $*\"; }; fail() { echo \"FAIL $*\"; fails=$((fails + 1)); }; info() { echo \"info $*\"; }\n"
              "fails=0\n"
              + ("curl() { return 22; }\n" if payload is None else "curl() { cat <<'JSON'\n" + json.dumps(payload) + "\nJSON\n}\n")
              + src + "\ncast_fault_check\necho \"fails=$fails hold_fails=$SEASON_HOLD_FAILS reasons=${#DEGRADED_REASONS[@]}\"\n")
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30).stdout


@needs_bash
def test_doctor_fails_on_a_gave_up_item_and_warns_on_a_pending_one():
    out = _doctor({"faults": [
        {"status": "gave-up", "kind": "photo-brief", "owner": "probe-a", "item": "npc-4", "attempts": 8, "reason": "timeout"},
        {"status": "pending", "kind": "gate-rewrite", "owner": "probe-a", "item": "npc-5", "attempts": 1, "reason": "no-answer"}]})
    assert "FAIL casting step GAVE UP at the retry cap and its substitute stands: photo-brief item=npc-4 owner=probe-a after 8 retries (last: timeout)" in out
    assert "warn casting step open: a substitute stands and gate-rewrite item=npc-5 owner=probe-a is retrying by itself (1 retries so far" in out
    assert "fails=1 hold_fails=1 reasons=1" in out  # a restart cannot cure it: --fix does not bounce for it; a pending one keeps the verdict off "healthy"


@needs_bash
def test_doctor_is_quiet_when_nothing_is_open_and_skips_an_older_build():
    assert "ok casting open faults: none" in _doctor({"faults": []})
    out = _doctor(None)
    assert "skipping" in out and "FAIL" not in out


def test_doctor_runs_the_check_in_diagnose():
    assert "  provider_balance_check\n  cast_fault_check\n  season_hold_check\n" in DOCTOR

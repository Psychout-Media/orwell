"""ORW-1461: nothing holds the event loop for more than 250 ms when cast authoring finishes.

12-04 on prod: when cast authoring ended, eleven GETs (state, health, roster, status) took 958-1635 ms and all ended
together: one synchronous call held the loop. Measured here: the fifteen authored re-shoots that fire at once at the
end of authoring each ran `image_generation_available` ON the loop (a DB read plus, per candidate image model, a
`/models` catalog probe over a new HTTP client); with a model that needs the probe the loop froze for seconds.

Only the network is faked: a local `/models` server (a 360-model catalog, 50 ms per answer), the engine's prompt read
and the image provider. The real availability check, settings, database and portrait pipeline run.
"""
import asyncio
import http.server
import importlib
import json
import threading
import time

import pytest

P = importlib.import_module("src.orwell_portraits")
G = importlib.import_module("src.loop_lag_guard")

GUARD_S = 0.25
CATALOG = json.dumps({"data": [{"id": f"vendor{i % 40}/model-{i}", "description": "d" * 1500}
                               for i in range(360)]}).encode()


class _Models(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        time.sleep(0.05)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(CATALOG)

    def log_message(self, *a):
        pass


@pytest.fixture
def models_base():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Models)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/v1"
    srv.shutdown()


@pytest.fixture
def endpoint(models_base):
    from core.database import SessionLocal, ModelEndpoint
    db = SessionLocal()
    try:
        db.query(ModelEndpoint).filter(ModelEndpoint.id == "orw1461-ep").delete()
        db.add(ModelEndpoint(id="orw1461-ep", name="Images", base_url=models_base, api_key="sk-test",
                             is_enabled=True, model_type="llm", owner=None))
        db.commit()
    finally:
        db.close()
    yield
    db = SessionLocal()
    try:
        db.query(ModelEndpoint).filter(ModelEndpoint.id == "orw1461-ep").delete()
        db.commit()
    finally:
        db.close()


async def _run_guarded(body, threshold=GUARD_S):
    guard = G.LoopLagGuard(threshold_s=threshold)
    guard.start()
    try:
        await asyncio.sleep(0.1)
        await body()
        await asyncio.sleep(0.2)  # let the watcher see the loop answer again
    finally:
        guard.stop()
    return guard


def test_the_end_of_cast_authoring_never_holds_the_loop(endpoint, monkeypatch, tmp_path):
    monkeypatch.setattr(P, "PORTRAITS_DIR", tmp_path / "portraits")
    monkeypatch.setattr(P, "PORTRAIT_LOG_PATH", tmp_path / "log.jsonl")
    monkeypatch.setattr(P, "image_gen_disabled", lambda: False)
    real = P._image_settings
    # a configured image model that the catalog probe must confirm (any model but GPT Image on OpenRouter or fal)
    monkeypatch.setattr(P, "_image_settings", lambda u: (True, "google/gemini-2.5-flash-image", real(u)[2]))
    from src import orwell_engine, orwell_photo_brief
    monkeypatch.setattr(orwell_photo_brief, "brief_enabled", lambda *a, **k: False)

    async def prompt(hid, user=None):
        await asyncio.sleep(0.01)
        return {"houseguestId": hid, "name": hid, "prompt": f"houseguest {hid}"}
    monkeypatch.setattr(orwell_engine, "get_portrait_prompt", prompt)

    async def allowed(ids, user):
        return ids
    monkeypatch.setattr(P, "adr0013_allowed_ids", allowed)
    shots = []

    async def shot(prompt, user, reference_png=None, keep_identity=True, _ctx=None):
        shots.append(prompt)
        await asyncio.sleep(0.05)
        return None
    monkeypatch.setattr(P, "_generate_one_inner", shot)

    async def burst():
        before = asyncio.all_tasks()
        for i in range(1, 16):  # what `warm_portraits` does when every houseguest's authoring gate opens together
            P.kickoff_authored_reshoot(f"npc:{i}", "orw1461-user")
        mine = asyncio.all_tasks() - before
        done, pending = await asyncio.wait(mine, timeout=20)
        for t in pending:
            t.cancel()
        assert not pending, "the re-shoots never finished"

    guard = asyncio.new_event_loop().run_until_complete(_run_guarded(burst))
    assert shots, "the burst never reached the image provider (the availability check said no)"
    assert G.held_s(guard) < GUARD_S, f"the event loop was held {G.held_s(guard) * 1000:.0f} ms (host delay {guard.max_watch_oversleep_s * 1000:.0f} ms): {guard.records}"
    assert G.real_stalls(guard, GUARD_S) == [], guard.records


def test_the_guard_names_the_code_that_held_the_loop():
    def a_blocking_call():
        time.sleep(0.4)

    async def body():
        a_blocking_call()

    guard = asyncio.new_event_loop().run_until_complete(_run_guarded(body))
    assert len(guard.records) == 1
    rec = guard.records[0]
    assert rec["blocked_s"] >= 0.3
    assert any("a_blocking_call" in f for f in rec["frames"]), rec


def test_concurrent_availability_checks_share_one_off_loop_check(monkeypatch):
    calls = []

    def slow_check(user):
        calls.append(threading.get_ident())
        time.sleep(0.1)
        return True
    monkeypatch.setattr(P, "image_gen_disabled", lambda: False)
    monkeypatch.setattr(P, "image_generation_available", slow_check)

    async def go():
        loop_thread = threading.get_ident()
        res = await asyncio.gather(*(P.image_generation_available_async("u") for _ in range(15)))
        again = await P.image_generation_available_async("u")  # a later call checks again (no stale cache)
        return loop_thread, res, again
    loop_thread, res, again = asyncio.new_event_loop().run_until_complete(go())
    assert res == [True] * 15 and again is True
    assert len(calls) == 2 and loop_thread not in calls


def test_a_slow_engine_call_is_named_with_the_calls_in_flight(monkeypatch, caplog):
    """The 12-04 stall was a wait on the engine (the loop was free): a slow engine call now names itself."""
    import logging
    E = importlib.import_module("src.orwell_engine")
    monkeypatch.setattr(E, "ENGINE_SLOW_MS", 100)
    # a fresh in-flight count: an earlier test whose engine call never finished (its loop was closed under it) must not leak in
    monkeypatch.setattr(E, "_ENGINE_INFLIGHT", {"n": 0})

    async def inner(name, args=None, user=None, timeout=None, quiet=False):
        await asyncio.sleep(0.15 if name == "getState" else 0.01)
        return {"ok": True}
    monkeypatch.setattr(E, "_call_inner", inner)

    async def go():
        await asyncio.gather(E._call("getPortraitPrompt", {}, user="u"), E._call("getPortraitPrompt", {}, user="u"),
                             E._call("getState", {}, user="u"))
    with caplog.at_level(logging.WARNING, logger=E.logger.name):
        asyncio.new_event_loop().run_until_complete(go())
    slow = [r.getMessage() for r in caplog.records if "[engine] slow call" in r.getMessage()]
    assert len(slow) == 1 and "getState took" in slow[0] and "2 other engine call(s) in flight" in slow[0]
    assert E._ENGINE_INFLIGHT["n"] == 0


def test_held_s_and_real_stalls_take_off_the_hosts_own_delay_but_keep_a_real_hold():
    """ORW-1427 (flake): on a loaded box every thread is delayed, so the tests count only what the app itself held. A hold longer than the host delay still counts."""
    g = G.LoopLagGuard(threshold_s=0.25)
    g.max_lag_s, g.max_watch_oversleep_s = 0.40, 0.35          # a starved host: the watcher thread was late by almost as much
    g.records = [{"blocked_s": 0.40, "host_delay_s": 0.35, "frames": []}]
    assert G.held_s(g) == pytest.approx(0.05) and G.real_stalls(g, 0.25) == []
    g.max_lag_s, g.max_watch_oversleep_s = 0.90, 0.02          # a synchronous call held the loop; the watcher was on time
    g.records = [{"blocked_s": 0.90, "host_delay_s": 0.02, "frames": ["x"]}]
    assert G.held_s(g) == pytest.approx(0.88) and len(G.real_stalls(g, 0.25)) == 1

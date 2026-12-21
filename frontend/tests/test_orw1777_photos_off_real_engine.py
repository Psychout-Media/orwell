"""ORW-1777 item 4 (ORW-1770): a cast warmed with photos that cannot come reaches move-in without a photos stage, through the REAL path. The cast is pre-seeded by a real engine (the
built bundle, a fresh pre-game sandbox, read through the FE engine client), its portrait prompts are the engine's own, and whether photos can come is read the way the box reads it: the real
`image_generation_switched_off` over the real settings and the real endpoint table (a DeepSeek-only install: its one enabled endpoint is DeepSeek's own API) or the real env kill switch. Nothing on that
path is patched. Only the model's casting stages (genesis, identity, card authoring) are stand-ins, since no model runs in CI; they finish each card the way the real ones do. Then the casting
status (`cast_progress`, the browser projection and the status-line stage), the interview's final readiness check (`ensure_ready`) and the engine's own move-in (`createCharacter`) run.
No photo is ever attempted. Roles only. Skips cleanly when the engine bundle is not built (`npm run build`)."""
import asyncio
import importlib
import json
import os
import shutil
import subprocess
import tempfile
import urllib.request

import pytest

pytestmark = pytest.mark.browser  # a real-stack file (the built engine): the browser lane builds `dist/` and allows no skip; fe-unit builds none and its skip ceiling is 0

importlib.import_module("src.agent_tools")  # prime the agent_tools <-> tool_schemas cycle
import src.orwell_engine as oe  # noqa: E402
from _ports import boot_server  # noqa: E402

P = importlib.import_module("src.orwell_prewarm")
PO = importlib.import_module("src.orwell_portraits")
REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DIST = os.path.join(REPO, "dist", "main.js")
USER = "orw1777-photos-off"


@pytest.fixture
def engine(monkeypatch):
    if not os.path.isfile(DIST):
        pytest.skip("engine bundle missing - run `npm run build` at the repo root")
    data = tempfile.mkdtemp(prefix="orw1777-photos-")

    def _spawn(port):
        env = dict(os.environ, ORWELL_DATA_DIR=data, ORWELL_ENGINE_PORT=str(port))
        log = os.path.join(data, f"engine-{port}.log")
        return subprocess.Popen(["node", DIST], cwd=REPO, env=env, stdout=open(log, "w"), stderr=subprocess.STDOUT), log

    proc, base = boot_server(_spawn, ready_path="/player/tools", budget_s=60)
    monkeypatch.setattr(oe, "ENGINE_URL", base)
    P.reset(USER)
    PO._NO_ENDPOINT_CACHE.clear()
    shots = []

    async def _no_photo(*a, **k):  # any attempt at a face is the failure under test
        shots.append(1)
        raise AssertionError("a photo was attempted with photos switched off")
    monkeypatch.setattr(PO, "_generate_one_inner", _no_photo)
    try:
        yield base, shots
    finally:
        P.reset(USER)
        PO._NO_ENDPOINT_CACHE.clear()
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
        shutil.rmtree(data, ignore_errors=True)


class _Genesis:
    async def run_genesis(self, cast, seed, user):
        return {"committed": 0}  # the engine's skeleton stands

    def strict_failed(self, user):
        return False


class _Identity:
    async def run_identity(self, cast, user, seed=None):
        return 0


class _Authoring:
    """Finishes every card, as a landed authoring run does (each card's gate, then the whole-cast gate)."""
    def strict_failed(self, user):
        return False

    def kickoff_authoring(self, cast, user, then=None, on_authored=None, write=None, seed=None):
        for c in cast:
            on_authored(c["id"])
        then()


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        out = loop.run_until_complete(coro)
        loop.run_until_complete(asyncio.sleep(0.2))  # let the background starts the warm schedules (portraits, habits) run their first step
        return out
    finally:
        loop.close()


def _warm_and_read():
    res = _run(P.prewarm_cast(USER, authoring=_Authoring(), identity=_Identity(), genesis=_Genesis()))
    assert res.get("warmed") is True and res.get("count", 0) > 0, res
    _run(P.warm_portraits(USER))  # the browser's call on the interview's first turn
    raw = P.cast_progress(USER)
    R = importlib.import_module("routes.orwell_routes")
    from src import stage_events
    ev = stage_events.cast_stage(raw)
    shown = R._project_for_browser(dict(raw, stage=ev), R._BROWSER_CAST_PROGRESS_SHAPE)  # what GET /api/orwell/cast-progress sends
    ready = _run(P.ensure_ready(USER))  # the interview's final step
    return raw, shown, ready


def _assert_moves_in(base, raw, shown, ready, shots):
    total = len(P._state(USER).prompts)
    assert total > 0 and raw["total"] == total and raw["faces"] == 0
    assert raw["phase"] == "ready" and raw.get("photosOff") is True
    assert "photos" not in raw["readiness"]["pending"] and raw["readiness"]["stage"] == "ready"
    assert shown["readiness"]["stage"] == "ready" and shown["stage"]["state"] == "done" and "n" not in shown["stage"]
    assert ready["stage"] == "ready" and "photos" not in ready.get("pending", [])
    assert shots == [], "a photo was attempted"
    # the engine's own move-in for this player: the season starts on the cast it warmed
    oe_loop = asyncio.new_event_loop()
    try:
        oe_loop.run_until_complete(oe._call("createCharacter", {"playerName": "The Player"}, user=USER))
        st = oe_loop.run_until_complete(oe.get_game_state(user=USER))
    finally:
        oe_loop.close()
    assert st.get("started") is True


def test_a_deepseek_only_install_casts_and_moves_in_with_no_photos_stage(engine, monkeypatch):
    base, shots = engine
    monkeypatch.delenv("ORWELL_DISABLE_IMAGE_GEN", raising=False)
    from core.database import SessionLocal, ModelEndpoint
    ep = "orw1777-deepseek"
    db = SessionLocal()
    try:   # a DeepSeek-only install: the one enabled endpoint is DeepSeek's own API (rows another test left are switched off for this test and back on after)
        others = [r.id for r in db.query(ModelEndpoint).filter(ModelEndpoint.is_enabled == True).all()]  # noqa: E712
        db.query(ModelEndpoint).filter(ModelEndpoint.id.in_(others)).update({"is_enabled": False}, synchronize_session=False)
        db.add(ModelEndpoint(id=ep, name="DeepSeek", base_url="https://api.deepseek.com", api_key="sk-test-orw1777", is_enabled=True, model_type="llm"))
        db.commit()
    finally:
        db.close()
    try:
        assert PO.image_generation_switched_off(USER) is True, "a DeepSeek-only install read as able to make photos"
        raw, shown, ready = _warm_and_read()
        _assert_moves_in(base, raw, shown, ready, shots)
    finally:
        db = SessionLocal()
        try:
            db.query(ModelEndpoint).filter(ModelEndpoint.id == ep).delete()
            db.query(ModelEndpoint).filter(ModelEndpoint.id.in_(others)).update({"is_enabled": True}, synchronize_session=False)
            db.commit()
        finally:
            db.close()
        PO._NO_ENDPOINT_CACHE.clear()


def test_the_env_kill_switch_casts_and_moves_in_with_no_photos_stage(engine, monkeypatch):
    base, shots = engine
    monkeypatch.setenv("ORWELL_DISABLE_IMAGE_GEN", "1")
    raw, shown, ready = _warm_and_read()
    _assert_moves_in(base, raw, shown, ready, shots)

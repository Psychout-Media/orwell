"""ORW-1205: a server restart during casting never throws finished work away, the casting readiness is a named stage
on /cast-progress, background casting counts as a live game for the updater, and a hard per-season guard on cast
photo spend (the photo ledger, one retry per NPC, the season image budget).

On 2026-12-01 two restarts during one casting interview each re-authored the cast for the same season and shot all
15 photos again (about $1.40); one season paid for 50 photos where 15 were needed. Roles only: every account, cast
member and prompt here is an invented probe."""
import asyncio
import importlib
import logging
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

P = importlib.import_module("src.orwell_prewarm")
PO = importlib.import_module("src.orwell_portraits")
G = importlib.import_module("src.orwell_cast_genesis")
I = importlib.import_module("src.orwell_cast_identity")
H = importlib.import_module("src.orwell_house_authoring")
E = importlib.import_module("src.orwell_engine")
L = importlib.import_module("src.orwell_warm_ledger")
C = importlib.import_module("src.orwell_portrait_check")

USER = "probe"
_REAL_CHECK_PASS = PO._portrait_check_pass


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


def _until(cond, timeout=5.0):
    async def _w():
        t = 0.0
        while not cond() and t < timeout:
            await asyncio.sleep(0.01)
            t += 0.01
        return cond()
    return _run(_w())


# ── a durable fake engine: the pre-game cast survives the front end's restart, as the real engine's does ──────────

class _Engine:
    def __init__(self, n=4):
        self.seed = 7
        self.npcs = {f"npc:{i}": {"v": 1, "authored": False, "draft": False} for i in range(1, n + 1)}

    def card(self, hid):
        n = self.npcs[hid]
        c = {"id": hid, "name": hid.upper()}
        if n["authored"]:
            c["authored"] = True
        if n["draft"]:
            c["biographyDraft"] = True
        return c

    def prompt(self, hid):
        v = self.npcs[hid]["v"]
        return {"houseguestId": hid, "name": hid.upper(), "prompt": f"a face for {hid} take {v}", "lookKey": f"{hid}|{v}"}

    async def pre_seed_cast(self, user=None, seed=None):
        return {"warmed": True, "seed": self.seed, "house": [self.card(h) for h in self.npcs],
                "portraitPrompts": [self.prompt(h) for h in self.npcs]}

    def bump_all(self):
        for n in self.npcs.values():
            n["v"] += 1


class _Authoring:
    """Authors each card (its look changes, as a real write-back's physical facet does). `crash_after` simulates the
    process dying mid-run: the rest are never authored and `then` never fires."""
    def __init__(self, eng, crash_after=None):
        self.eng, self.crash_after, self.authored = eng, crash_after, []

    def strict_failed(self, user):
        return False

    def kickoff_authoring(self, cast, user, then=None, on_authored=None, write=None, seed=None):
        for i, c in enumerate(cast):
            if self.crash_after is not None and i >= self.crash_after:
                return
            n = self.eng.npcs[c["id"]]
            n["v"] += 1
            n["authored"], n["draft"] = True, False
            self.authored.append(c["id"])
            on_authored(c["id"])
        then()


@pytest.fixture
def world(tmp_path, monkeypatch):
    eng = _Engine()
    calls = {"genesis": 0, "identity": 0, "house": 0, "gen": 0}
    monkeypatch.setattr(PO, "PORTRAITS_DIR", tmp_path / "portraits")
    monkeypatch.setattr(PO, "PORTRAIT_LOG_PATH", tmp_path / "log.jsonl")
    monkeypatch.setattr(PO, "image_generation_available", lambda user: True)
    monkeypatch.setattr(PO, "image_gen_disabled", lambda: False)
    monkeypatch.setattr(PO, "_no_image_endpoint", lambda user, fresh=False: False)  # ORW-1770: this world has an image endpoint
    monkeypatch.setattr(PO, "portrait_parallel", lambda user=None: 3)
    monkeypatch.setenv("ORWELL_IMAGE_SPEND_FILE", str(tmp_path / "image-spend.json"))

    async def _inner(prompt, user, reference_png=None, keep_identity=True, _ctx=None):
        calls["gen"] += 1
        return f"PNG-{calls['gen']}".encode()
    monkeypatch.setattr(PO, "_generate_one_inner", _inner)

    async def _approve(png, prompt, user, ref, retry_of=None, upgrade=False):
        return png, {"ok": True, "problems": [], "reshot": False}
    monkeypatch.setattr(PO, "_portrait_check_pass", _approve)

    async def _allowed(ids, user):
        return list(ids)
    monkeypatch.setattr(PO, "adr0013_allowed_ids", _allowed)

    async def _none(*a, **k):
        return {}
    monkeypatch.setattr(PO, "_record_image_beats", _none)
    monkeypatch.setattr(PO, "dedupe_lookalikes", _none)
    monkeypatch.setattr(PO, "cast_look_pass", _none)
    monkeypatch.setattr(importlib.import_module("src.orwell_photo_brief"), "brief_enabled", lambda user: False)

    async def _gpp(hid, user=None):
        return eng.prompt(str(hid))
    monkeypatch.setattr(E, "get_portrait_prompt", _gpp)

    # Genesis, identity and the house: the REAL modules (their idempotency is what is under test); only the model
    # call underneath is faked. Each re-authors the cast, so a second run changes every look.
    async def _genesis_once(roster, seed, owner, write=None):
        calls["genesis"] += 1
        eng.bump_all()
        for n in eng.npcs.values():
            n["authored"], n["draft"] = True, True  # ORW-438: genesis folds a draft biography marked authored
        G._mark_committed(owner, seed, len(eng.npcs))
        return {"committed": len(eng.npcs)}
    monkeypatch.setattr(G, "_run_genesis_once", _genesis_once)

    async def _llm(owner=None):
        return object()
    monkeypatch.setattr(I, "_resolve_llm_fn", _llm)
    monkeypatch.setattr(G, "_resolve_llm_fn", _llm)

    async def _seed_identity(cast, llm_fn, write, seed):
        calls["identity"] += 1
        eng.bump_all()
        return len(cast)
    monkeypatch.setattr(I, "seed_cast_identity", _seed_identity)

    async def _author_house(brief, seed, llm_fn, write):
        calls["house"] += 1
        return {"accepted": True}
    monkeypatch.setattr(H, "author_house", _author_house)

    _restart()
    yield eng, calls
    _restart()


def _restart():
    """What a process restart loses: every in-memory latch and task registry. The engine and the disk stay."""
    P.reset()
    G._COMMITTED.clear()
    G._IN_FLIGHT.clear()
    G._STRICT_FAILED.clear()
    I._APPLIED.clear()
    H._DONE.clear()
    PO._INFLIGHT.clear()
    PO._GEN_PROGRESS.clear()
    PO._IMAGE_GATES.clear()
    PO.cancel_face_retries(USER)
    PO._FACE_RETRY.clear()
    PO._LAST_BACKFILL_AT.clear()


def _warm(eng, auth):
    res = _run(P.prewarm_cast(USER, engine=eng, authoring=auth))
    _run(P.warm_portraits(USER))  # the browser's call, as on the interview's first turn
    return res


def _files(eng):
    out = {}
    for hid in eng.npcs:
        f = PO.portrait_file(USER, hid)
        out[hid] = f.read_bytes() if f is not None else None
    return out


# ── 1. persist and resume ─────────────────────────────────────────────────────────────────────────────────────────

def test_a_restart_mid_prewarm_resumes_only_unfinished_work(world):
    eng, calls = world
    _warm(eng, _Authoring(eng, crash_after=2))   # two houseguests authored, then the process dies
    assert _until(lambda: sum(1 for b in _files(eng).values() if b) == 2)
    before = _files(eng)
    assert calls == {"genesis": 1, "identity": 1, "house": 1, "gen": 2}

    _restart()                                   # the deploy restart
    auth = _Authoring(eng)
    _warm(eng, auth)                             # the page reloads and asks for the warm again
    assert _until(lambda: all(_files(eng).values()))
    _run(asyncio.sleep(0.1))
    after = _files(eng)

    assert calls["genesis"] == 1 and calls["identity"] == 1 and calls["house"] == 1   # the cast is never re-authored
    assert sorted(auth.authored) == ["npc:3", "npc:4"]                                 # only the unfinished ones
    assert calls["gen"] == 4                      # zero generate calls for the two finished houseguests
    assert after["npc:1"] == before["npc:1"] and after["npc:2"] == before["npc:2"]     # the same image files


def test_a_restart_after_a_finished_warm_regenerates_nothing(world):
    eng, calls = world
    _warm(eng, _Authoring(eng))
    assert _until(lambda: all(_files(eng).values()))
    before = _files(eng)
    _restart()
    auth = _Authoring(eng)
    _warm(eng, auth)
    _run(asyncio.sleep(0.2))
    assert auth.authored == [] and calls["gen"] == 4 and _files(eng) == before
    assert P.cast_progress(USER)["readiness"]["stage"] == "ready"


def test_steps_are_inferred_from_the_engines_durable_cast_when_the_ledger_is_missing(world, tmp_path):
    """A season that was mid-casting when this change deployed has no ledger record: an authored card proves the
    skeleton, house and identity already ran."""
    eng, calls = world
    _warm(eng, _Authoring(eng, crash_after=1))
    assert _until(lambda: _files(eng)["npc:1"] is not None)
    _restart()
    L.LEDGER_PATH.unlink()
    _warm(eng, _Authoring(eng))
    assert _until(lambda: all(_files(eng).values()))
    assert calls["genesis"] == 1 and calls["identity"] == 1 and calls["gen"] == 4


def test_a_new_season_starts_clean(world):
    eng, calls = world
    _warm(eng, _Authoring(eng))
    assert _until(lambda: all(_files(eng).values()))
    P.reset_user_season(USER)
    assert L.record(USER) == {}


# ── 2. readiness: a named stage plus counts on /cast-progress ─────────────────────────────────────────────────────

def test_cast_progress_names_the_pending_stage_with_counts(world):
    eng, calls = world

    class _Slow(_Authoring):
        def kickoff_authoring(self, cast, user, then=None, on_authored=None, write=None, seed=None):
            self.then, self.on_authored, self.cast = then, on_authored, cast

    slow = _Slow(eng)
    _run(P.prewarm_cast(USER, engine=eng, authoring=slow, server_portraits=False))
    r = P.cast_progress(USER)["readiness"]
    assert r == {"stage": "profiles", "done": 0, "total": 4, "pending": ["profiles", "photos"]}
    slow.on_authored("npc:1")
    assert P.cast_progress(USER)["readiness"]["done"] == 1
    for c in slow.cast[1:]:
        slow.on_authored(c["id"])
    slow.then()
    r = P.cast_progress(USER)["readiness"]
    assert r["stage"] == "photos" and r["done"] == 0 and r["total"] == 4

    # the interview's final step: the idle portrait warm is started and the stage is reported
    r = _run(P.ensure_ready(USER))
    assert r["stage"] in ("photos", "ready")
    assert _until(lambda: P.cast_progress(USER)["readiness"]["stage"] == "ready")
    assert P.cast_progress(USER)["readiness"] == {"stage": "ready", "done": 4, "total": 4, "pending": []}


def test_the_browser_projection_carries_the_readiness():
    R = importlib.import_module("routes.orwell_routes")
    out = R._project_for_browser({"phase": "faces", "total": 4, "faces": 1, "authored": 4,
                                  "readiness": {"stage": "photos", "done": 1, "total": 4, "pending": ["photos"]}},
                                 R._BROWSER_CAST_PROGRESS_SHAPE)
    assert out["readiness"] == {"stage": "photos", "done": 1, "total": 4, "pending": ["photos"]}
    assert "authored" not in out


def test_the_move_in_snapshot_is_captured_during_casting_and_applied_at_season_start(world, monkeypatch):
    Z = importlib.import_module("src.orwell_zeitgeist")
    eng, calls = world
    L.begin_season(USER, eng.seed)
    captures, written = [], []

    async def _capture(research_fn, llm_fn, write_fn, *, captured_for, captured_at):
        captures.append(1)
        return await write_fn({"slices": {"news": ["probe"]}, "capturedFor": captured_for, "capturedAt": captured_at})
    monkeypatch.setattr(Z, "capture_zeitgeist", _capture)

    async def _research(owner):
        return None
    monkeypatch.setattr(Z, "_live_research_fn", _research)
    monkeypatch.setattr(importlib.import_module("src.orwell_cast_authoring"), "_resolve_llm_fn", _llm_any)

    async def _record(snapshot, user=None):
        written.append(snapshot)
        return {"accepted": True}
    monkeypatch.setattr(E, "record_world_snapshot", _record)

    _run(_start_capture())
    assert _until(lambda: P._WORLD.get(USER) == "done")
    assert written == []                          # held, not written: the season has not started
    _restart()
    _run(_start_capture())                        # a restart keeps the held capture: no second capture
    assert _until(lambda: P._WORLD.get(USER) == "done")
    assert len(captures) == 1
    res = _run(Z.run_capture(USER))               # season start
    assert res.get("accepted") and len(written) == 1 and len(captures) == 1


async def _start_capture():
    P.start_world_capture(USER)  # needs the running loop, as in the route


async def _llm_any(owner=None):
    return object()


# ── 3. the hard guard on photo spend ──────────────────────────────────────────────────────────────────────────────

def _shoot(eng, hids, **kw):
    return _run(PO.generate_and_store([eng.prompt(h) for h in hids], USER, record_beats=False, **kw))


def test_an_approved_photo_is_never_regenerated_for_the_same_season_and_look(world):
    eng, calls = world
    L.begin_season(USER, eng.seed)
    _shoot(eng, ["npc:1"])
    assert calls["gen"] == 1 and PO.photo_ledger(USER)["npcs"]["npc_1"]["approved"] is True
    PO.discard_portraits(USER, ["npc:1"])       # any path that drops the file (a regenerate lever, a stale sweep)
    _shoot(eng, ["npc:1"])                      # ... and any path that asks again
    _shoot(eng, ["npc:1"], force_ids=["npc:1"])  # the upgrader's forced re-shoot
    assert calls["gen"] == 1
    eng.npcs["npc:1"]["v"] += 1                  # a real change of look is a new photo
    _shoot(eng, ["npc:1"])
    assert calls["gen"] == 2


def test_a_failed_photo_check_gets_one_retry_then_the_best_photo_is_kept(world, monkeypatch):
    eng, calls = world
    L.begin_season(USER, eng.seed)
    monkeypatch.setattr(PO, "_portrait_check_pass", _REAL_CHECK_PASS)  # the real check pass, with a failing check
    soft = []
    log_rings = importlib.import_module("src.log_rings")
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda cls, *a, **k: soft.append(cls))

    async def _fails(png, facts, user):
        return {"ok": False, "problems": ["wrong-age"]}
    monkeypatch.setattr(C, "check_portrait", _fails)
    monkeypatch.setattr(C, "check_enabled", lambda user=None: True)
    monkeypatch.setattr(C, "has_border", lambda png: False)

    _shoot(eng, ["npc:1"])
    assert calls["gen"] == 2                     # the first shot plus its one retry
    _shoot(eng, ["npc:1"], force_ids=["npc:1"])  # an upgrader pass on the failed photo
    PO.discard_portraits(USER, ["npc:1"])
    _shoot(eng, ["npc:1"])
    assert calls["gen"] == 2
    assert "portraits:check-retry-spent" in soft
    assert PO.check_reshoot_cap() == 1 and PO.photo_check_retry_bound() == 0


def test_the_season_image_budget_refuses_past_its_limit(world, monkeypatch, caplog):
    eng = _Engine(n=6)
    _, calls = world
    L.begin_season(USER, eng.seed)

    async def _gpp(hid, user=None):
        return eng.prompt(str(hid))
    monkeypatch.setattr(E, "get_portrait_prompt", _gpp)
    from src import settings
    real = settings.get_setting
    monkeypatch.setattr(settings, "get_setting",
                        lambda k, d=None: 4 if k == "portrait_season_image_budget" else real(k, d))
    with caplog.at_level(logging.WARNING):
        _shoot(eng, list(eng.npcs))
    assert calls["gen"] == 4
    assert PO.photo_ledger(USER)["count"] == 4
    assert any("[portraits] budget" in r.getMessage() and r.levelno == logging.WARNING for r in caplog.records)
    assert sum(1 for b in (PO.portrait_file(USER, h) for h in eng.npcs) if b) == 4   # the season keeps what it has
    assert PO.season_image_budget() == 4
    monkeypatch.setattr(settings, "get_setting", real)
    assert PO.season_image_budget() == PO.SEASON_IMAGE_BUDGET_DEFAULT == 20


def test_the_photo_ledger_survives_a_restart(world):
    eng, calls = world
    L.begin_season(USER, eng.seed)
    _shoot(eng, ["npc:1"])
    _restart()
    PO.discard_portraits(USER, ["npc:1"])
    _shoot(eng, ["npc:1"])
    assert calls["gen"] == 1


# ── 4. the updater counts casting as a live game ─────────────────────────────────────────────────────────────────

ROOT = Path(__file__).resolve().parents[2]
LIB = ROOT / "deploy" / "orwell-live-game.sh"
needs_bash = pytest.mark.skipif(shutil.which("bash") is None, reason="bash required")


def _bash(script):
    env = {k: v for k, v in os.environ.items() if not k.startswith("ORWELL_UPDATE_")}
    r = subprocess.run(["bash", "-c", f"set -euo pipefail; . '{LIB}'; {script}"], capture_output=True, text=True,
                       timeout=60, env=env)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@needs_bash
def test_casting_activity_reads_as_a_live_game(tmp_path):
    db = tmp_path / "app.db"
    assert _bash(f"live_game_cast_activity_seconds '{db}'") == "none"
    (tmp_path / "cast-activity").touch()
    age = int(_bash(f"live_game_cast_activity_seconds '{db}'"))
    assert 0 <= age < 30
    assert _bash("live_game_merge_idle 2000 25") == "25"      # the newer signal wins
    assert _bash("live_game_merge_idle '' 25") == "25"        # no player message yet: casting still counts
    assert _bash("live_game_merge_idle 10 25") == "10"
    assert _bash("live_game_merge_idle 2000 none") == "2000"
    old = time.time() - 3600
    os.utime(tmp_path / "cast-activity", (old, old))
    assert int(_bash(f"live_game_cast_activity_seconds '{db}'")) >= 3599
    link = tmp_path / "l" / "cast-activity"
    link.parent.mkdir()
    link.symlink_to(tmp_path / "cast-activity")
    assert _bash(f"live_game_cast_activity_seconds '{tmp_path / 'l' / 'app.db'}'") == "none"


@needs_bash
def test_a_deferred_update_waits_while_casting_runs(tmp_path):
    """The whole wait loop: no player message for a long time, but the cast warm is working, so the update waits;
    once casting work stops it proceeds."""
    marker = tmp_path / "cast-activity"
    marker.touch()
    run = tmp_path / "run"
    ops = tmp_path / "ops"
    ops.mkdir()
    out = _bash(f"""
        T=1000000; SLEEPS=0
        export ORWELL_RUN_DIR='{run}'
        _update_defer_now() {{ echo $T; }}
        _update_defer_sleep() {{ T=$((T + $1)); SLEEPS=$((SLEEPS + 1)); [[ $SLEEPS -ge 2 ]] && rm -f '{marker}'; :; }}
        live_game_idle_seconds() {{ printf '%s' 5000; }}
        update_wait_for_idle_game '{tmp_path}/app.db' '{ops}' 0 ''
        echo "SLEEPS=$SLEEPS"
    """)
    assert "Update deferred" in out
    assert "SLEEPS=2" in out and "proceeding with the update" in out


def test_prewarm_touches_the_activity_marker(world):
    eng, calls = world
    P._LAST_ACTIVITY["at"] = 0.0
    _warm(eng, _Authoring(eng))
    assert Path(P.activity_marker_path()).exists()


def test_the_shared_status_line_names_the_readiness_stage():
    """ORW-1204's status component reads the `stage` event: it now follows the first pending move-in stage."""
    S = importlib.import_module("src.stage_events")
    ev = S.cast_stage({"phase": "authoring", "total": 15, "authored": 0,
                       "readiness": {"stage": "cast", "done": 1, "total": 3, "pending": ["cast", "profiles", "photos"]}})
    assert (ev["stage"], ev["n"], ev["of"], ev["label"]) == ("cast", 1, 3, "Setting up your season")
    ev = S.cast_stage({"phase": "faces", "total": 15, "faces": 9,
                       "readiness": {"stage": "photos", "done": 9, "total": 15, "pending": ["photos"]}})
    assert (ev["stage"], ev["n"], ev["of"]) == ("faces", 9, 15)
    assert S.cast_stage({"phase": "retrying", "total": 15, "readiness": {"stage": "profiles", "done": 3, "total": 15}})["stage"] == "retrying"


# ── ORW-1454: the cue counts each card as it is written, not only after the whole-cast passes ───────────────────────

def test_cast_progress_counts_written_cards_before_the_portrait_gates_open(world):
    """Prod 2026-12-04: "Building your cast 0/15" for ~100 s while the cards were being written, because the per-NPC gate
    (on_authored) fires only after the whole-cast passes. The written count moves per card; then "checking"; then photos."""
    eng, calls = world

    class _Writing(_Authoring):
        written = set()

        def kickoff_authoring(self, cast, user, then=None, on_authored=None, write=None, seed=None):
            self.then, self.on_authored, self.cast = then, on_authored, cast

        def cards_written(self, user):
            return set(self.written)

    w = _Writing(eng)
    _run(P.prewarm_cast(USER, engine=eng, authoring=w, server_portraits=False))
    ids = [c["id"] for c in w.cast]
    w.written = {ids[0], ids[1]}
    r = P.cast_progress(USER)["readiness"]
    assert (r["stage"], r["done"], r["total"]) == ("profiles", 2, 4)
    from src import stage_events as S
    ev = S.cast_stage(P.cast_progress(USER))
    assert (ev["stage"], ev["n"], ev["of"]) == ("authoring", 2, 4)
    w.written = set(ids)
    r = P.cast_progress(USER)["readiness"]
    assert r["stage"] == "checking"
    ev = S.cast_stage(P.cast_progress(USER))
    assert ev["label"] == "Checking the cast together" and "n" not in ev
    for h in ids:
        w.on_authored(h)
    w.then()
    assert P.cast_progress(USER)["readiness"]["stage"] in ("photos", "ready")  # past the writing stages (the fixture may hold photos)


def test_author_cast_counts_a_card_the_moment_it_is_written():
    import json as _json
    from src import orwell_cast_authoring as ca
    npc = {"biography": "A seeded floor biography that the engine keeps when the writer omits its own.", "id": "npc:9", "age": 22,
           "presentation": "western ranch",
           "physicalCharacteristics": {"hair": "short brown hair", "heightBuild": "tall and lean", "style": "x", "distinguishingMark": "none notable"}}
    pc = {"heightBuild": "tall and lean", "skinTone": "tan", "hair": "short brown hair", "facialFeatures": "a square jaw",
          "distinguishingMark": "none notable", "ageLook": "youthful", "style": "a pearl-snap shirt and boots",
          "wardrobe": ["pearl-snap shirt", "worn boots"], "onCamera": "leans in with a half smile; at the kitchen counter."}
    reply = _json.dumps({"biography": "A blunt rancher from Texas who came up the hard way. Friends call him loyal.",
                         "vocation": "rancher", "physicalCharacteristics": pc})
    seen_at_gate = []

    async def llm_fn(messages):
        return reply

    async def write_fn(p):
        return {"accepted": True}

    _run(ca.author_cast([dict(npc)], llm_fn, write_fn, lambda h: seen_at_gate.append(ca.cards_written("u1454")), user="u1454"))
    assert ca.cards_written("u1454") == {"npc:9"}
    assert seen_at_gate == [{"npc:9"}]  # written was already counted when the portrait gate opened

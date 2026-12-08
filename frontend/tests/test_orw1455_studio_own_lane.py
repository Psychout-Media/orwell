"""ORW-1455 / ORW-1463: the player's own studio photo while the 15-photo cast warm runs.

12-04 on prod: the player's three options queued behind fifteen screen-test photos and were made one after another
(2 min 39 s from upload to options); the one long generate request was dropped by the phone browser and answered 504
when it finally ended; a second generate bought three more images while the first options were on screen.

Only the provider call is faked (`_generate_one_inner`, with a realistic delay scaled down by SCALE); the image gates,
the first-contact lock, the photo ledger and the spend cap all run for real. Roles only; no player text.
"""
import asyncio
import importlib
import io
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

P = importlib.import_module("src.orwell_portraits")

SCALE = 1 / 20            # 20 s of provider time becomes 1 s (0.4 s left too little room above a loaded runner's own delays: ORW-76)
SHOT_S = 20 * SCALE       # one image from the provider (prod: ~20 s each on 12-04)
CHECK_S = 4 * SCALE       # one vision photo check


def _png(tag=0):
    b = io.BytesIO()
    Image.new("RGB", (32, 32), (tag % 255, 90, 110)).save(b, "PNG")
    return b.getvalue()


def _prompts(n):
    return [{"houseguestId": f"npc:{i}", "name": f"G{i}", "prompt": f"prompt {i}"} for i in range(1, n + 1)]


class FakeProvider:
    """The provider behind every gate: each call takes SHOT_S. Records who was in flight when."""

    def __init__(self):
        self.calls = []        # (hid, start, end)
        self.live = {"cast": 0, "player": 0}
        self.max_live = {"cast": 0, "player": 0}

    async def __call__(self, prompt, user, reference_png=None, keep_identity=True, _ctx=None):
        if _ctx is not None:
            _ctx["host"] = "images.fake.test"
        hid = str(P._CURRENT_HID.get() or "-")
        who = "player" if hid == P.PLAYER_PORTRAIT_ID else "cast"
        self.live[who] += 1
        self.max_live[who] = max(self.max_live[who], self.live[who])
        t0 = time.monotonic()
        try:
            await asyncio.sleep(SHOT_S)
        finally:
            self.live[who] -= 1
        self.calls.append((hid, t0, time.monotonic()))
        return _png(len(self.calls))

    def bought(self, who="player"):
        return sum(1 for h, _a, _b in self.calls if (h == P.PLAYER_PORTRAIT_ID) == (who == "player"))


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "PORTRAITS_DIR", tmp_path / "portraits")
    monkeypatch.setattr(P, "AVATARS_DIR", tmp_path / "avatars")
    monkeypatch.setattr(P, "HEADSHOTS_DIR", tmp_path / "headshots")
    monkeypatch.setattr(P, "PORTRAIT_LOG_PATH", tmp_path / "log.jsonl")
    monkeypatch.setattr(P, "image_generation_available", lambda user: True)
    monkeypatch.setattr(P, "image_gen_disabled", lambda: False)
    monkeypatch.setattr(P, "portrait_parallel", lambda user=None: 3)
    monkeypatch.setattr(P, "season_image_budget", lambda user=None: 200)

    async def check(png, *a, **k):
        await asyncio.sleep(CHECK_S)
        return png, None
    monkeypatch.setattr(P, "_portrait_check_pass", check)
    from src import orwell_image_spend, orwell_photo_brief
    monkeypatch.setattr(orwell_photo_brief, "brief_enabled", lambda *a, **k: False)  # no network in a test
    monkeypatch.setattr(orwell_image_spend, "allow", lambda *a, **k: True)
    monkeypatch.setattr(orwell_image_spend, "record", lambda *a, **k: None)
    prov = FakeProvider()
    monkeypatch.setattr(P, "_generate_one_inner", prov)
    P.reset_billing_breaker()
    for name in ("_INFLIGHT", "_GEN_PROGRESS", "_IMAGE_GATES", "_STUDIO_GATES", "_STUDIO_RUNS", "_STUDIO_JOBS",
                 "_OPENING_IDS", "_FIRST_CONTACT_LOCK"):
        getattr(P, name, {}).clear()
    P.save_player_intake("u", _png(), "reference")
    yield prov
    P.cancel_face_retries("u")
    P.reset_billing_breaker()


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


# ── ORW-1455: own lane, parallel, fast ──────────────────────────────────────────

def test_the_players_options_arrive_fast_while_the_15_photo_cast_warm_runs(env):
    prov = env

    async def go():
        # the whole cast moves in during the opening scene, so every houseguest's face is queued first (ORW-1205 order)
        P.set_opening_ids("u", [f"npc:{i}" for i in range(1, 16)])
        cast = asyncio.ensure_future(P.generate_and_store(_prompts(15), "u", record_beats=False))
        # wait until the cast fills the image queue: the moment the player uploaded on 12-04
        for _ in range(2000):
            g = P._IMAGE_GATES and next(iter(P._IMAGE_GATES.values()))
            if g and g.live >= 3 and P._PROVIDER_PROVEN["ok"]:
                break
            await asyncio.sleep(0.005)
        else:
            raise AssertionError("the cast warm never filled the image queue")
        t0 = time.monotonic()
        studio = asyncio.ensure_future(P.generate_studio_candidates("u", 3))
        first = None
        while not studio.done():
            if first is None and P.candidate_count("u") >= 1:
                first = time.monotonic() - t0
            await asyncio.sleep(0.005)
        res = await studio
        all_three = time.monotonic() - t0
        cast_running_when_done = not cast.done()
        await cast
        return res, first if first is not None else all_three, all_three, cast_running_when_done

    res, first, all_three, cast_running = _run(go())
    assert res == {"generated": 3}
    # acceptance (scaled): the first option within 30 s, all three within 45 s, while the cast is still being made
    assert first <= 30 * SCALE, f"first option after {first / SCALE:.0f} scaled s"
    assert all_three <= 45 * SCALE, f"three options after {all_three / SCALE:.0f} scaled s"
    assert cast_running, "the player's options waited for the cast warm to finish"
    # the three options were made at the same time, in their own lane; the cast lane kept its own limit of 3
    assert prov.max_live["player"] == 3
    assert prov.max_live["cast"] <= 3
    assert prov.bought("player") == 3 and prov.bought("cast") == 15


def test_the_player_lane_does_not_wait_on_the_cast_lanes_first_contact(env):
    """Fresh process (provider not proven yet): a cast photo is the one first-contact call in its lane; the player's
    first option must not queue behind it."""
    prov = env
    starts = {}

    async def go():
        cast = asyncio.ensure_future(P.generate_and_store(_prompts(15), "u", record_beats=False))
        await asyncio.sleep(SHOT_S / 4)  # the cast's first contact call is in flight, nothing proven yet
        assert not P._PROVIDER_PROVEN["ok"]
        t0 = time.monotonic()
        await P.generate_studio_candidates("u", 3)
        player = [(a, b) for h, a, b in prov.calls if h == P.PLAYER_PORTRAIT_ID]
        starts["player"] = min(a for a, _b in player) - t0
        starts["all"] = max(b for _a, b in player) - t0
        await cast

    _run(go())
    assert starts["player"] < SHOT_S / 2, "the player's first call waited for the cast's first contact"
    # options 2 and 3 leave the first-contact line the moment the cast's first photo proves the provider
    assert starts["all"] < 2 * SHOT_S


# ── ORW-1455 / ORW-1463: a job the page starts and watches; images only on an explicit action ──────────

def _job_until_done(user="u"):
    async def go():
        P.start_studio_job(user)
        await P.wait_studio_job(user, timeout=10)
    _run(go())


def test_start_answers_at_once_and_reports_each_option_as_it_lands(env):
    async def go():
        t0 = time.monotonic()
        r = P.start_studio_job("u")
        await P.wait_studio_job("u", timeout=SHOT_S / 4)       # the request's hold, shorter than one image
        held = time.monotonic() - t0
        snap = P.studio_snapshot("u")
        mid = P.intake_status("u")
        await P.wait_studio_job("u", timeout=10)
        return r, held, snap, mid, P.intake_status("u")

    r, held, snap, mid, end = _run(go())
    assert r["started"] is True and held < SHOT_S
    assert snap["state"] == "running" and snap["job"]["total"] == 3 and mid["generating"] is True
    assert end["generating"] is False and end["job"]["state"] == "done" and end["job"]["made"] == 3
    assert [o["index"] for o in end["options"]] == [0, 1, 2]
    assert all(o["v"] and o["ref"].endswith("?v=" + o["v"]) for o in end["options"])


def test_a_retry_a_reload_or_a_repeated_request_never_buys(env):
    prov = env
    _job_until_done()
    assert prov.bought() == 3
    # the start / retry / reload intent with options for this photo: a read
    assert P.start_studio_job("u")["started"] is False
    # "Generate 3 more" from a page that has not shown every option (a lost response): a read
    assert P.start_studio_job("u", more=True, seen=2)["why"] == "unseen-options"
    assert P.start_studio_job("u", more=True)["why"] == "unseen-options"
    assert prov.bought() == 3


def test_generate_3_more_adds_options_and_a_repeated_request_id_starts_nothing(env):
    prov = env
    _job_until_done()
    before = {o["index"]: o["v"] for o in P.studio_options("u")}

    async def go():
        a = P.start_studio_job("u", more=True, seen=3, rid="r1")
        b = P.start_studio_job("u", more=True, seen=3, rid="r1")        # the same tap delivered twice (joins)
        await P.wait_studio_job("u", timeout=10)
        c = P.start_studio_job("u", more=True, seen=3, rid="r1")        # a late repeat after the job ended
        return a, b, c
    a, b, c = _run(go())
    assert a["started"] and not b["started"] and not c["started"]
    assert prov.bought() == 6
    after = {o["index"]: o["v"] for o in P.studio_options("u")}
    assert sorted(after) == [0, 1, 2, 3, 4, 5]
    assert all(after[i] == v for i, v in before.items()), "made options were replaced without being asked"


def test_a_new_photo_starts_a_new_set(env):
    import os
    prov = env
    _job_until_done()
    src = P._intake_dir("u") / "source.png"
    t = P._candidate_path("u", 0).stat().st_mtime + 10
    os.utime(src, (t, t))  # the player uploaded a different photo after those options
    async def go():
        r = P.start_studio_job("u")
        await P.wait_studio_job("u", timeout=10)
        return r
    assert _run(go())["started"] is True
    assert prov.bought() == 6 and [o["index"] for o in P.studio_options("u")] == [0, 1, 2]


# ── the routes: no long request, no 504, a pick saves exactly the option tapped ───────────────────────

@pytest.fixture
def client(env, monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "false")
    orwell_routes = importlib.import_module("routes.orwell_routes")
    app = FastAPI()
    app.include_router(orwell_routes.setup_orwell_routes())
    with TestClient(app, raise_server_exceptions=False) as c:   # one event loop across requests, like uvicorn
        r = c.post("/api/orwell/portrait/intake", files={"file": ("me.png", _png(), "image/png")}, data={"mode": "reference"})
        assert r.json()["ok"] is True
        yield c


def test_generate_answers_within_the_hold_and_the_page_polls_to_the_options(client, env, monkeypatch):
    monkeypatch.setattr(P, "STUDIO_HOLD_S", 0.05)
    slow = FakeProvider()
    monkeypatch.setattr(P, "_generate_one_inner", slow)
    t0 = time.monotonic()
    r = client.post("/api/orwell/portrait/studio/generate?reuse=1&rid=a")
    assert r.status_code == 200 and time.monotonic() - t0 < SHOT_S
    assert r.json()["state"] == "running"
    # a reload / a second tab / a retry of the lost answer while it runs: joins, buys nothing
    assert client.post("/api/orwell/portrait/studio/generate?reuse=1&rid=b").json()["state"] == "running"
    for _ in range(2000):
        st = client.get("/api/orwell/portrait/intake").json()
        if not st["generating"]:
            break
        time.sleep(0.01)
    assert st["job"]["state"] == "done" and len(st["options"]) == 3
    assert slow.bought() == 3
    # the start intent again (the page reloaded after the options were made): the same options, nothing bought
    again = client.post("/api/orwell/portrait/studio/generate?reuse=1&rid=c").json()
    assert again["state"] == "done" and again["generated"] == 3 and slow.bought() == 3


def test_tapping_an_option_saves_that_option_and_a_stale_pick_is_refused(client, env):
    for _ in range(2000):
        st = client.post("/api/orwell/portrait/studio/generate?reuse=1").json()
        if st["state"] != "running":
            break
        time.sleep(0.02)
    opts = st["candidates"]
    assert len(opts) == 3
    png = client.get(opts[1]["ref"]).content
    stale = client.post("/api/orwell/portrait/studio/finalize", json={"index": 1, "v": "0"})
    assert stale.status_code == 409
    ok = client.post("/api/orwell/portrait/studio/finalize", json={"index": 1, "v": opts[1]["v"]}).json()
    assert ok == {"ok": True, "finalized": True}
    assert client.get("/api/orwell/avatar").content == png   # exactly the option tapped
    assert env.bought() == 3

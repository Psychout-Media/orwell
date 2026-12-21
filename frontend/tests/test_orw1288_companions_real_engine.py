"""ORW-1288 (TC-2.11): an unnamed "come with me" takes the people the ENGINE has the player talking with, never who the narration shows. A REAL engine (the built bundle) holding a game
reached by PLAYING (seed 7: the premiere entrances, then messages passing the clock until a houseguest sits in another zone of the backyard). The narration has that far houseguest jump up and
come along; the engine has them across the yard, outside the conversation. The player walks to another room and the pre-reply companion seat runs: that houseguest must still be where the
engine had them. Roles only: every name and id comes from the engine. Skips cleanly when the engine bundle is not built (`npm run build`)."""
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
from src import engine_read_cache, orwell_companions as oc, plan_commit as pc  # noqa: E402
from _ports import boot_server  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DIST = os.path.join(REPO, "dist", "main.js")


def _call(base, name, args=None):
    req = urllib.request.Request(base + "/player/call", data=json.dumps({"name": name, "args": args or {}}).encode(), method="POST",
                                 headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        out = json.loads(r.read() or b"{}")
    assert "result" in out, f"{name} -> {out}"
    return out["result"]


@pytest.fixture(scope="module")
def yard_engine():
    if not os.path.isfile(DIST):
        pytest.skip("engine bundle missing - run `npm run build` at the repo root")
    data = tempfile.mkdtemp(prefix="orw1288-yard-")

    def _spawn(port):
        env = dict(os.environ, ORWELL_DATA_DIR=data, ORWELL_ENGINE_PORT=str(port))
        return subprocess.Popen(["node", DIST], cwd=REPO, env=env, stdout=open(os.path.join(data, f"engine-{port}.log"), "w"), stderr=subprocess.STDOUT), None
    proc, base = boot_server(_spawn, ready_path="/player/tools", budget_s=60)
    try:
        _call(base, "createCharacter", {"playerName": "The Player", "seed": 7})
        n = [0]

        def say():
            n[0] += 1
            _call(base, "noteMessage", {"messageId": f"p1288-{n[0]}"})
        say()
        for _ in range(80):  # the premiere entrances, one release each
            ent = (_call(base, "premiereIntros") or {}).get("entrance")
            if not ent or ent.get("stage") == "done":
                break
            _call(base, "advanceGame")
        for _ in range(80):  # the house moves as the clock moves; stop when someone sits across the yard from the player
            wa = _call(base, "moveTo", {"room": "backyard"}) or {}
            if wa.get("room") == "backyard" and any(p.get("outOfEarshot") for p in wa.get("present") or []):
                break
            say()
            say()
        else:
            pytest.fail("no houseguest was ever seated across the yard from the player")
        st = _call(base, "getGameState")   # the engine walks one more houseguest out to the player (an engine move, the test's setup): the one the player will be talking with
        asleep = {a.get("id") for a in st.get("asleep") or [] if isinstance(a, dict)}
        here = {p.get("id") for p in wa.get("present") or []}
        for h in st.get("house") or []:
            if h.get("id") in here or h.get("id") in asleep or (h.get("status") or "active") != "active" or h.get("id") == (st.get("player") or {}).get("id"):
                continue
            if (_call(base, "moveHouseguest", {"id": h["id"], "room": "backyard"}) or {}).get("status") != "moved":
                continue
            if any(p.get("id") == h["id"] and not p.get("outOfEarshot") for p in (_call(base, "whereabouts") or {}).get("present") or []):
                break
        else:
            pytest.fail("no houseguest could be seated within earshot of the player")
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
        shutil.rmtree(data, ignore_errors=True)


def test_a_houseguest_the_narration_takes_along_but_the_engine_has_across_the_yard_stays(yard_engine, monkeypatch):
    monkeypatch.setattr(oe, "ENGINE_URL", yard_engine)
    engine_read_cache.clear()
    oc.clear(None)
    pc.reset_partner()
    wa = _call(yard_engine, "getGameState")["whereabouts"]
    far = next(p for p in wa["present"] if p.get("outOfEarshot"))
    near = next(p for p in wa["present"] if not p.get("outOfEarshot"))
    narration = f'{far["name"]} hops up from across the yard. "Wait for me!" {far["name"]} falls into step beside you as you go.'
    pc.remember_turn_scene(None, "backyard", [near["id"]])   # what the plan commit leaves after it records this message's scene with the houseguest the player is talking to

    async def turn():
        await oc.update(None, "Come with me.", narration, reseat=False)
        after = _call(yard_engine, "moveTo", {"room": "kitchen"})
        assert after.get("room") == "kitchen", after.get("room")
        engine_read_cache.clear()
        return await oc.enforce(None)
    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(turn())
    finally:
        loop.close()
        engine_read_cache.clear()
    try:
        assert far["id"] not in oc.companions_of(None)
        here = {p.get("id") for p in (_call(yard_engine, "whereabouts") or {}).get("present") or []}
        assert far["id"] not in here, "the far houseguest followed the narration into the kitchen"
        assert near["id"] in oc.companions_of(None) and near["id"] in here, "the houseguest the engine has the player talking with did not come along"
    finally:
        oc.clear(None)
        pc.reset_partner()

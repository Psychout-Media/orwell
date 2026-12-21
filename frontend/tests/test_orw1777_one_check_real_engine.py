"""ORW-1777 items 2 and 3: the one check's finale-crown rule (ORW-1766) and its out-of-earshot correction (ORW-1737), reached through the REAL path: a real engine (the built bundle) holding a
game reached by PLAYING, read by the one check's own default reader (`one_check._default_reader`, the FE engine client pointed at that engine), then `one_check.run_check`. No hand-built house,
no hand-set snapshot: the field names and shapes the rules read (`phase`, `finished`, `house[].status`, `whereabouts.present[].outOfEarshot`) are the engine's own. Only the rule under test is
registered, so no model judge runs. Roles only: every name comes from the engine's board. Skips cleanly when the engine bundle is not built (`npm run build`)."""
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
from src import engine_read_cache, one_check  # noqa: E402
from _a64_decisions import NEVER_AUTO_ANSWERED, answer_for  # noqa: E402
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


def _engine_on(data):
    def _spawn(port):
        env = dict(os.environ, ORWELL_DATA_DIR=data, ORWELL_ENGINE_PORT=str(port))
        log = os.path.join(data, f"engine-{port}.log")
        return subprocess.Popen(["node", DIST], cwd=REPO, env=env, stdout=open(log, "w"), stderr=subprocess.STDOUT), log
    return boot_server(_spawn, ready_path="/player/tools", budget_s=60)


def _stop(proc):
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except Exception:
        proc.kill()


def _check(base, monkeypatch, rule_module, text):
    """The one check as a turn runs it: the default reader (no reader passed) reads the engine; only `rule_module`'s rule is registered. Returns (snapshot the reader gave, every finding of that rule)."""
    monkeypatch.setattr(oe, "ENGINE_URL", base)
    engine_read_cache.clear()
    one_check.reset_registry()
    rule_module.register()
    try:
        ctx = one_check.CheckContext(None, "game")
        loop = asyncio.new_event_loop()
        try:
            res = loop.run_until_complete(one_check.run_check(ctx, text))
            snap = loop.run_until_complete(ctx.snapshot())
        finally:
            loop.close()
    finally:
        one_check.reset_registry()
        engine_read_cache.clear()
    assert res.result != one_check.RESULT_UNREADABLE and not res.errors, res
    return snap, [f for f in (*res.findings, *res.counted) if f.rule == rule_module.RULE]


# ---- ORW-1766: a crowning claim while the jury's votes are still being read ----

def _answer_or_advance(base):
    p = (_call(base, "gameStatus") or {}).get("pending") or {}
    if p.get("kind") and p["kind"] not in NEVER_AUTO_ANSWERED:
        return _call(base, "submitDecision", answer_for(p))
    return _call(base, "advanceGame")


@pytest.fixture(scope="module")
def finale_engine():
    """A season replayed to the final eviction (scripts/stage-finale-snapshot.ts, the ORW-298 staging; generated at test time, never committed), then PLAYED on through the final eviction,
    the statements and the jurors' questions, stopping right after the first jury vote is read: the finale is on and not finished."""
    if not os.path.isfile(DIST):
        pytest.skip("engine bundle missing - run `npm run build` at the repo root")
    out = tempfile.mkdtemp(prefix="orw1777-stage-")
    r = subprocess.run(["npx", "tsx", "scripts/stage-finale-snapshot.ts", out, "npc"], cwd=REPO, capture_output=True, text=True, timeout=900)
    assert r.returncode == 0, r.stderr[-800:]
    data = json.loads(r.stdout.strip().splitlines()[-1])["dir"]
    proc, base = _engine_on(data)
    try:
        for _ in range(300):
            res = _answer_or_advance(base)
            if ((res or {}).get("event") or {}).get("beat") == "finale-reveal":
                break
        else:
            pytest.fail("the staged finale never reached the jury's vote reading")
        yield base
    finally:
        _stop(proc)
        shutil.rmtree(out, ignore_errors=True)


def test_crowning_a_finalist_mid_reveal_is_a_finding_and_once_the_board_is_finished_it_is_not(finale_engine, monkeypatch):
    from src.one_check_rules import finale_crown as fc
    st = _call(finale_engine, "getGameState")
    assert st.get("phase") == "finale" and st.get("finished") is False
    finalist = next(h["name"] for h in st["house"] if (h.get("status") or "active") == "active")
    draft = f"The vote is read and the room gasps. {finalist} has won the season."

    snap, hits = _check(finale_engine, monkeypatch, fc, draft)
    assert {"phase", "finished", "house"} <= set(snap), "the one check's reader dropped a field the crown rule reads"
    assert len(hits) == 1 and finalist in hits[0].sentence and hits[0].mode == one_check.MODE_FINDING

    for _ in range(40):  # read the rest of the votes: the engine crowns at `finished`
        if _call(finale_engine, "getGameState").get("finished"):
            break
        _answer_or_advance(finale_engine)
    _snap, hits = _check(finale_engine, monkeypatch, fc, draft)
    assert _snap.get("finished") is True and hits == []


# ---- ORW-1737: a houseguest at the far end of the yard speaks ----

@pytest.fixture(scope="module")
def yard_engine():
    """A season started by PLAYING (createCharacter, the premiere entrances, messages passing the clock), the player standing in the backyard with a houseguest seated in another zone."""
    if not os.path.isfile(DIST):
        pytest.skip("engine bundle missing - run `npm run build` at the repo root")
    data = tempfile.mkdtemp(prefix="orw1777-yard-")
    proc, base = _engine_on(data)
    try:
        _call(base, "createCharacter", {"playerName": "The Player", "seed": 7})
        n = [0]

        def say():
            n[0] += 1
            _call(base, "noteMessage", {"messageId": f"p1777-{n[0]}"})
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
        yield base
    finally:
        _stop(proc)
        shutil.rmtree(data, ignore_errors=True)


def test_a_far_end_houseguest_who_speaks_gets_the_out_of_earshot_correction(yard_engine, monkeypatch):
    from src.one_check_rules import presence
    wa = _call(yard_engine, "getGameState")["whereabouts"]
    far = next(p["name"] for p in wa["present"] if p.get("outOfEarshot"))
    draft = f'The sun is low over the yard.\n\n@[{far}] — "Come over here, I need you." The words carry across the whole yard.'

    snap, hits = _check(yard_engine, monkeypatch, presence, draft)
    assert any(p.get("outOfEarshot") is True for p in snap["whereabouts"]["present"]), "the one check's reader dropped the engine's earshot flag"
    assert far in (one_check.snapshot_facts(snap).get("out_of_earshot") or [])   # one or more may sit at the far end
    mine = [h for h in hits if h.sentence and far in h.sentence]
    assert mine, f"the presence rule did not flag the far houseguest's speech: {hits}"
    c = mine[0].correction
    assert far in c and "out of earshot" in c and "cannot be heard" in c
    assert f"{far} is not here" not in c   # they ARE in the room: seen, never heard

"""ORW-1224: the main authoring run and a straggler backfill never author the same houseguest in parallel (about 26 deep calls for a 15-person cast, last writer wins).
A houseguest the main run has claimed is skipped by a backfill; once the run has ended it is free again. Roles only."""
import asyncio
import importlib

ca = importlib.import_module("src.orwell_cast_authoring")


def _setup(monkeypatch, authored):
    async def pipeline(user):
        return {"started": True, "house": [{"id": f"npc:{i}"} for i in range(1, 16)]}

    async def fake_run(subset, user, on_authored=None, write=None, seed=None):
        authored.append([h["id"] for h in subset])
        return len(subset)
    monkeypatch.setattr(ca, "pipeline_cast_for", pipeline)
    monkeypatch.setattr(ca, "run_authoring", fake_run)
    ca._AUTHORING_INFLIGHT.clear()


def test_a_backfill_skips_houseguests_the_main_run_is_authoring(monkeypatch, run):
    authored = []
    _setup(monkeypatch, authored)
    ca._claim_authoring("u", [f"npc:{i}" for i in range(1, 12)])  # the main run holds 11 of 15
    n = run(ca.backfill_unauthored([f"npc:{i}" for i in range(1, 16)], "u"))
    assert authored == [[f"npc:{i}" for i in range(12, 16)]], authored
    assert n == 4


def test_a_backfill_for_only_claimed_houseguests_authors_nothing(monkeypatch, run):
    authored = []
    _setup(monkeypatch, authored)
    ca._claim_authoring("u", ["npc:1", "npc:2"])
    assert run(ca.backfill_unauthored(["npc:1", "npc:2"], "u")) == 0
    assert authored == []


def test_once_the_run_ends_the_houseguests_are_free_again(monkeypatch, run):
    authored = []
    _setup(monkeypatch, authored)
    claimed = ca._claim_authoring("u", ["npc:1", "npc:2"])
    ca._release_authoring("u", claimed)
    assert run(ca.backfill_unauthored(["npc:1", "npc:2"], "u")) == 2
    assert ca._AUTHORING_INFLIGHT.get("u") is None, "the backfill releases its own claim"


def test_the_main_run_holds_the_whole_cast_until_it_finishes(monkeypatch, run):
    seen = {}
    ran = []

    async def fake_run(cast, owner, on_authored=None, write=None, seed=None):
        seen["during"] = set(ca._AUTHORING_INFLIGHT.get("u", set()))
        return 0
    monkeypatch.setattr(ca, "run_authoring", fake_run)
    ca._AUTHORING_INFLIGHT.clear()

    async def go():
        ca.kickoff_authoring([{"id": f"npc:{i}"} for i in range(1, 4)], "u", then=lambda: ran.append(1))
        for _ in range(50):
            if ran:
                break
            await asyncio.sleep(0.01)
    run(go())
    assert seen["during"] == {"npc:1", "npc:2", "npc:3"}
    assert ca._AUTHORING_INFLIGHT.get("u") is None


def test_a_stale_claim_from_a_hung_run_is_taken_over(monkeypatch, run):
    """A run that never returns must not hold its houseguests forever: a claim older than the TTL is stale and a backfill authors them."""
    authored = []
    _setup(monkeypatch, authored)
    ca._claim_authoring("u", ["npc:1", "npc:2"])
    ca._AUTHORING_INFLIGHT["u"]["npc:1"] -= ca._AUTHORING_CLAIM_TTL_S + 1  # npc:1's claim is stale, npc:2's is fresh
    n = run(ca.backfill_unauthored(["npc:1", "npc:2"], "u"))
    assert authored == [["npc:1"]] and n == 1

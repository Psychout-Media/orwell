"""Feature 0070 (FE lane) — the LIVE wiring: an advance must actually fire the off-screen
texture enrichment, and the enrichment must actually reach the engine write-back.

The engine seam (recordOffscreenSceneTexture / getOffscreenSceneSkeletons) is proven by the TS
boundary test (tests/unit/offscreenTextureBoundary.test.ts). What that test CANNOT see is whether
the FE ever CALLS it — exactly the silent-no-op failure mode CLAUDE.md warns about for FE-driven
write-backs. These tests pin the FE half: the driver resolves its deps the same proven way the
other write-backs do, the write-back fires with voiced prose, it is content-only and fail-soft,
and `do_advance_game` kicks it off.

Roles only — no names (CLAUDE.md testing rule). Flavor only — nothing here touches a game outcome.
"""
import asyncio

import pytest

from src import orwell_offscreen_texture as T


ASKED = {"tone": "hushed", "brief": "two people talking very low", "wanted": 6}
HEARD = "- two low voices, quickly hushed.\n2. a long whisper and a tight reply.\n\"murmuring that never quite carries.\""


@pytest.fixture(autouse=True)
def _engine_asks(monkeypatch):
    async def asks(user=None):
        return [dict(ASKED)]

    monkeypatch.setattr("src.orwell_engine.get_offscreen_scene_skeletons", asks)


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


# ── run_enrich: the write-back actually fires with sound lines ────────────────────────────────

def test_run_enrich_writes_each_asked_tone_back_as_clean_lines(monkeypatch):
    prompts: list = []

    async def fake_llm(messages):
        prompts.append(messages)
        return HEARD

    async def fake_resolve(owner):
        return fake_llm

    writes: list = []

    async def fake_write(tone, lines, user=None):
        writes.append((tone, lines, user))
        return {"ok": True}

    monkeypatch.setattr("src.orwell_cast_authoring._resolve_llm_fn", fake_resolve)
    monkeypatch.setattr("src.orwell_engine.record_offscreen_scene_texture", fake_write)

    assert _run(T.run_enrich(owner="player-1")) == {"voiced": 1, "total": 1}
    assert writes == [("hushed", ["two low voices, quickly hushed.", "a long whisper and a tight reply.",
                                  "murmuring that never quite carries."], "player-1")]
    text = " ".join(m["content"] for m in prompts[0])
    assert ASKED["brief"] in text and "npc:" not in text, "the request carries the brief and nothing about the game"


# ── fail-soft: no model ⇒ the deterministic template stands, no write fires ──────────────────────

def test_run_enrich_no_model_writes_nothing(monkeypatch):
    async def fake_resolve(owner):
        return None  # no utility model resolves

    wrote = {"called": False}

    async def fake_write(tone, lines, user=None):
        wrote["called"] = True
        return {"ok": True}

    monkeypatch.setattr("src.orwell_cast_authoring._resolve_llm_fn", fake_resolve)
    monkeypatch.setattr("src.orwell_engine.record_offscreen_scene_texture", fake_write)

    result = _run(T.run_enrich(owner="player-1"))

    assert result.get("reason") == "no-model"
    assert wrote["called"] is False, "no model ⇒ the engine's template stands; nothing is written"


def test_run_enrich_empty_model_output_does_not_write(monkeypatch):
    async def fake_resolve(owner):
        async def llm(messages):
            return "   "
        return llm

    wrote = {"called": False}

    async def fake_write(tone, lines, user=None):
        wrote["called"] = True
        return {"ok": True}

    monkeypatch.setattr("src.orwell_cast_authoring._resolve_llm_fn", fake_resolve)
    monkeypatch.setattr("src.orwell_engine.record_offscreen_scene_texture", fake_write)

    assert _run(T.run_enrich(owner="player-1")) == {"voiced": 0, "total": 1}
    assert wrote["called"] is False


# ── do_advance_game kicks off the enrichment (the wiring that was missing) ───────────────────────

def test_do_advance_game_kicks_off_enrichment(monkeypatch):
    from src import tool_implementations as TI

    async def fake_advance(user=None, **_kw):
        return {"phase": "nominations", "beatSeq": 5}

    monkeypatch.setattr("src.orwell_engine.advance_game", fake_advance)
    monkeypatch.setattr("src.orwell_engine.remember_pending", lambda res, user=None: None)

    kicked: list = []
    monkeypatch.setattr(
        "src.orwell_offscreen_texture.kickoff_enrich",
        lambda owner=None: kicked.append(owner),
    )

    out = _run(TI.do_advance_game("", owner="player-1"))

    assert out["exit_code"] == 0
    assert kicked == ["player-1"], "advance must fire the off-screen texture enrichment"


def test_do_advance_game_advance_failure_does_not_kick_off(monkeypatch):
    """If the advance itself errors, there is no new tick to enrich — and enrichment must not run."""
    from src import tool_implementations as TI

    async def boom(user=None, **_kw):
        raise RuntimeError("engine down")

    monkeypatch.setattr("src.orwell_engine.advance_game", boom)

    kicked: list = []
    monkeypatch.setattr(
        "src.orwell_offscreen_texture.kickoff_enrich",
        lambda owner=None: kicked.append(owner),
    )

    out = _run(TI.do_advance_game("", owner="player-1"))

    assert out["exit_code"] == 1
    assert kicked == [], "a failed advance must not trigger enrichment"


def test_kickoff_enrich_schedules_background_task_and_never_raises(monkeypatch):
    """The kickoff is fire-and-forget on the running loop (the production path): it schedules the
    enrichment as a background task, never blocks/raises into the caller, and the in-flight guard
    clears after the run so the next tick runs normally.

    Driven through the suite's sync `_run` helper: the scenario runs ON the loop, so kickoff_enrich
    takes the `loop.create_task` branch, and the scheduled task drains before `_run` returns."""
    runs = {"count": 0}

    async def fake_resolve(owner):
        runs["count"] += 1
        return None  # no model ⇒ run_enrich returns fast, no engine calls

    monkeypatch.setattr("src.orwell_cast_authoring._resolve_llm_fn", fake_resolve)

    async def scenario():
        T._IN_FLIGHT.discard("player-1")
        T.kickoff_enrich("player-1")  # running loop present → loop.create_task branch (production path)
        assert "player-1" in T._IN_FLIGHT, "guard is held while the background task is in flight"
        for _ in range(5):            # let the scheduled background task run to completion
            await asyncio.sleep(0)

    _run(scenario())
    assert "player-1" not in T._IN_FLIGHT, "the in-flight guard clears after the run"
    assert runs["count"] == 1


# ── G5 close-out (BE-103): the 0062 zeitgeist actually reaches the voicing prompt ─────────────────

def test_run_enrich_fetches_zeitgeist_and_colors_the_voicing_prompt(monkeypatch):
    """docs/features/0062-world-snapshot-zeitgeist.md §5 requires off-screen society/gossip prompts to
    receive the frozen move-in zeitgeist. Before the G5 fix, `worldSnapshotView` had zero FE callers —
    this pins that `run_enrich` now calls it and the returned `offscreenPrompt` block reaches the
    voicing LLM's prompt."""
    seen_messages: list = []

    async def fake_llm(messages):
        seen_messages.append(messages)
        return HEARD

    async def fake_resolve(owner):
        return fake_llm

    async def fake_write(tone, lines, user=None):
        return {"ok": True}

    view_calls: list = []

    async def fake_world_snapshot_view(user=None):
        view_calls.append(user)
        return {
            "capturedFor": "2026-07-01",
            "source": "web_search",
            "slices": {},
            "offscreenPrompt": "the house moved in with a heat wave dominating the news",
        }

    monkeypatch.setattr("src.orwell_cast_authoring._resolve_llm_fn", fake_resolve)
    monkeypatch.setattr("src.orwell_engine.record_offscreen_scene_texture", fake_write)
    monkeypatch.setattr("src.orwell_engine.world_snapshot_view", fake_world_snapshot_view)

    result = _run(T.run_enrich(owner="player-1"))

    assert result == {"voiced": 1, "total": 1}
    assert view_calls == ["player-1"], "worldSnapshotView must actually be called — not a dead endpoint"
    assert len(seen_messages) == 1
    user_msg = seen_messages[0][1]["content"]
    assert "heat wave dominating the news" in user_msg, \
        "the zeitgeist block must reach the voicing prompt, not just be fetched and dropped"


def test_run_enrich_zeitgeist_fetch_failure_is_fail_soft(monkeypatch):
    """A worldSnapshotView read failure must never block writing (0062 §6 — flavor only)."""
    async def fake_llm(messages):
        return HEARD

    async def fake_resolve(owner):
        return fake_llm

    writes: list = []

    async def fake_write(tone, lines, user=None):
        writes.append(tone)
        return {"ok": True}

    async def boom_world_snapshot_view(user=None):
        raise RuntimeError("engine unreachable")

    monkeypatch.setattr("src.orwell_cast_authoring._resolve_llm_fn", fake_resolve)
    monkeypatch.setattr("src.orwell_engine.record_offscreen_scene_texture", fake_write)
    monkeypatch.setattr("src.orwell_engine.world_snapshot_view", boom_world_snapshot_view)

    assert _run(T.run_enrich(owner="player-1")) == {"voiced": 1, "total": 1}
    assert writes == ["hushed"]


def test_voicing_messages_omits_zeitgeist_section_when_absent():
    assert "world they moved in with" not in T._voicing_messages(ASKED["brief"], 6)[1]["content"]


def test_voicing_messages_includes_zeitgeist_section_when_present():
    user = T._voicing_messages(ASKED["brief"], 6, zeitgeist="a heat wave dominates the news")[1]["content"]
    assert "world they moved in with" in user and "a heat wave dominates the news" in user


def test_kickoff_enrich_dedupes_overlapping_runs(monkeypatch):
    """A second kickoff while one is still in flight for the same user is dropped."""
    started = {"count": 0}

    async def scenario():
        gate = asyncio.Event()

        async def fake_resolve(owner):
            started["count"] += 1
            await gate.wait()  # hold the first run open so the second overlaps it
            return None

        monkeypatch.setattr("src.orwell_cast_authoring._resolve_llm_fn", fake_resolve)

        T._IN_FLIGHT.discard("player-2")
        T.kickoff_enrich("player-2")     # starts, then blocks on the gate
        await asyncio.sleep(0)
        T.kickoff_enrich("player-2")     # in flight → dropped
        await asyncio.sleep(0)
        assert started["count"] == 1, "the overlapping second kickoff is dropped by the in-flight guard"

        gate.set()                       # release the first run
        for _ in range(5):
            await asyncio.sleep(0)

    _run(scenario())
    assert "player-2" not in T._IN_FLIGHT

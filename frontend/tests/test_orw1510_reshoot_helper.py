"""ORW-1510: the shared portrait-test helpers never pass on work that has not run, and never reach the real engine.

`_kick_reshoot` waited 5 s for the reshoot it kicked and then returned silently, so on a loaded runner test_orw480 asserted on a reshoot
that had not happened yet (`calls == []`). And with the setting `portrait_brief_enabled` on, every generation first read the roster from
the real engine (ConnectError on every run) inside that work. Now the helper waits for the kicked tasks and the tasks they start, and fails
naming them past its bound; the `tmp_portraits` fixture keeps briefs off unless a test turns them on.
"""
import asyncio
import importlib

import pytest

import tests.test_adr0013_backfill_gate as H
from tests.test_adr0013_backfill_gate import (  # noqa: F401  (the fixture and the stubs the portrait tests share)
    _kick_reshoot, _stub_gate, _stub_generate, _stub_prompts, _stub_provider, tmp_portraits)

orwell_portraits = importlib.import_module("src.orwell_portraits")
PB = importlib.import_module("src.orwell_photo_brief")


def _face(monkeypatch):
    _stub_gate(monkeypatch, False)
    _stub_provider(monkeypatch, True)
    _stub_prompts(monkeypatch, suffix=" EDITED LOOK")
    orwell_portraits._write_portrait("u", "npc:1", b"LIVE-FACE", "HG npc:1", fingerprint=orwell_portraits._prompt_fingerprint("photoreal npc:1"))


def test_a_reshoot_still_running_fails_the_helper_instead_of_passing_silently(tmp_portraits, monkeypatch):
    _face(monkeypatch)

    async def stuck(prompt, user, reference_png=None, keep_identity=True):
        await asyncio.sleep(3600)                # a generation that never finishes inside the bound
    monkeypatch.setattr(orwell_portraits, "_generate_one", stuck)
    monkeypatch.setattr(H, "KICK_DRAIN_S", 0.5)
    with pytest.raises(pytest.fail.Exception, match="still had"):
        _kick_reshoot("npc:1", "u")
    for t in asyncio.all_tasks(asyncio.get_event_loop()):   # leave no stuck task behind for the next test on this loop
        t.cancel()


def test_the_fixture_keeps_briefs_off_so_a_reshoot_never_reads_the_engine_roster(tmp_portraits, monkeypatch):
    _face(monkeypatch)
    calls = _stub_generate(monkeypatch)

    async def no_engine(*a, **k):
        raise AssertionError("the brief step read the roster from the engine")
    monkeypatch.setattr(PB, "_roster_cards", no_engine)
    assert PB.brief_enabled("u") is False
    _kick_reshoot("npc:1", "u")
    assert calls and "EDITED LOOK" in calls[0]   # the edit re-shot from the engine's own prompt

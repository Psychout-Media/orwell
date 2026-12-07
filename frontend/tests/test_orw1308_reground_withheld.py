"""ORW-1308 (TC-4.8): the removal gate's measurement run. With ORWELL_REGROUND_WITHHELD on, the queued next-turn correction notes are drained and counted
(`desync-reground-withheld`) but never reach the prompt; off (the default) they are voiced exactly as before. Roles only."""
import asyncio

from routes import chat_helpers
from src import orwell_engine
from src import orwell_sync_ledger as ledger


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _patch_framing(monkeypatch):
    async def fake_state(user=None, **kw):
        return {"started": True, "phase": "eviction", "moment": "eviction"}

    async def fake_moment(moment, user=None, **_kw):
        return {"systemPrompt": "MOMENT-PROMPT"}

    async def fake_status(user=None):
        return {"week": 5, "phase": "eviction", "hoh": {"id": "npc:1"}, "nominees": [], "veto": {}, "pending": None}

    async def no_advance(user=None, **kw):
        raise AssertionError("no advance while framing a settled phase here")

    monkeypatch.setattr(orwell_engine, "get_game_state", fake_state)
    monkeypatch.setattr(orwell_engine, "get_moment_prompt", fake_moment)
    monkeypatch.setattr(orwell_engine, "game_status", fake_status)
    monkeypatch.setattr(orwell_engine, "advance_game", no_advance)
    monkeypatch.setattr("src.settings.game_build_enabled", lambda: True)


def test_withheld_notes_are_counted_not_sent(monkeypatch):
    user = "orw1308-withheld"
    monkeypatch.setenv("ORWELL_REGROUND_WITHHELD", "1")
    monkeypatch.delenv("ORWELL_FLAGS_OFF", raising=False)
    chat_helpers._DESYNC_REGROUND[user] = "RE-GROUND ON THE BOARD — withhold-me."
    _patch_framing(monkeypatch)
    preface = []
    _run(chat_helpers.apply_game_framing(preface, user, False, session_id="sess-w"))
    assert "withhold-me" not in preface[0]["content"], "the note never reaches the prompt"
    assert "RE-GROUND" not in preface[0]["content"]
    totals = ledger.get_belt_totals(user)
    assert totals.get("desync-reground-withheld") == 1
    assert "desync-reground-voiced" not in totals
    assert user not in chat_helpers._DESYNC_REGROUND, "the queue is drained, so a note never piles up"


def test_default_still_voices_the_note(monkeypatch):
    user = "orw1308-default"
    monkeypatch.delenv("ORWELL_REGROUND_WITHHELD", raising=False)
    chat_helpers._DESYNC_REGROUND[user] = "RE-GROUND ON THE BOARD — voice-me."
    _patch_framing(monkeypatch)
    preface = []
    _run(chat_helpers.apply_game_framing(preface, user, False, session_id="sess-v"))
    assert "voice-me." in preface[0]["content"]
    assert ledger.get_belt_totals(user).get("desync-reground-voiced") == 1


def test_the_diagnostic_off_profile_forces_it_off(monkeypatch):
    monkeypatch.setenv("ORWELL_REGROUND_WITHHELD", "1")
    monkeypatch.setenv("ORWELL_FLAGS_OFF", "1")
    from src import settings
    assert settings.reground_withheld_enabled() is False

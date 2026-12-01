"""Review of #3136 (thread 4663351644): a hidden BEAT cue turn must never be folded into the record as player speech.

The Continue press through a played eviction vote (ORW-771), the veto draw (ORW-924), a ceremony result or a decision card (ORW-919) sends a hidden
production cue as the chat message. The narration that answers it is longer than the E22 floor, so when the richer scene extraction declined, the
E22 fallback wrote "Scene (auto-recorded): the player said: '(Production cue ...'" - production's instruction saved as the player's words.
"""
import asyncio
import importlib

import pytest

chat_helpers = importlib.import_module("routes.chat_helpers")
orwell_engine = importlib.import_module("src.orwell_engine")
fold_ledger = importlib.import_module("src.fold_ledger")

NARRATION = "The living room goes still as the votes are read one by one, and every houseguest watches the two nominees on the couch without a word. " * 2
CUES = [
    "(Production cue — the player pressed Continue through the eviction vote. Voice the beat the game's facts hand you, short, with no ballot content.)",
    chat_helpers._DRAW_BEAT_CUE_PREFIX + ". Voice the draw.)",
    chat_helpers._CEREMONY_RESULT_BEAT_CUE_PREFIX + ". Voice the result.)",
    chat_helpers._DECISION_BEAT_CUE_PREFIX + ". Voice it.)",
]


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


@pytest.fixture(autouse=True)
def _clean():
    chat_helpers._fallback_in_flight.clear(); fold_ledger.clear_all()
    yield
    chat_helpers._fallback_in_flight.clear(); fold_ledger.clear_all()


def _spy(monkeypatch):
    calls, extracts = [], []

    async def rec(*a, **k):
        calls.append((a, k)); return {"ok": True}
    monkeypatch.setattr(orwell_engine, "record_interaction", rec)

    async def declined(user, player_message, narration):
        extracts.append(player_message); return False
    monkeypatch.setattr(chat_helpers, "_e22_rich_extract", declined)
    return calls, extracts


@pytest.mark.parametrize("cue", CUES)
def test_a_beat_cue_turn_records_no_scene_and_never_saves_the_cue_as_player_speech(monkeypatch, cue):
    calls, extracts = _spy(monkeypatch)
    out = _run(chat_helpers.ensure_turn_recorded("u", cue, NARRATION, []))
    assert out is False
    assert calls == []      # no floor digest quoting the cue as "the player said"
    assert extracts == []   # and no paid extraction of the cue as the player's line


def test_control_an_ordinary_player_message_still_gets_the_fallback(monkeypatch):
    calls, _ = _spy(monkeypatch)
    _run(chat_helpers.ensure_turn_recorded("u", "I lean over and tell Dana she is safe with me this week.", NARRATION, []))
    assert len(calls) == 1
    assert "Dana she is safe" in str(calls[0])  # the player's own words are what the floor digest quotes

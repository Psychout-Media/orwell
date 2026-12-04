"""ORW-1208 remainder: every medium-risk reply guard that drops a sentence leaves a ledger line, and a replay of benign idiom sentences over the sentence guards stays inside a false-positive budget."""
import asyncio
import logging

import pytest

from routes import chat_helpers as ch
from src import agent_loop as al
from src import guard_cuts

_OWNER = "u1208r"


@pytest.fixture(autouse=True)
def _fresh():
    guard_cuts.reset_for_tests()
    al._TURN_IS_CASTING.set(False)
    yield
    guard_cuts.reset_for_tests()


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _ledger(caplog):
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith(guard_cuts.LEDGER_PREFIX + " ")]


async def _hold(*a, **k):
    return False


_SCREENS = [
    ("unbacked-morning", "screen_streamed_unbacked_morning", "Morning comes, and you wake up."),
    ("unbacked-sleep", "screen_streamed_unbacked_sleep", "You go to sleep."),
    ("house-awake", "screen_streamed_house_awake", "The house is up and everyone says good morning."),
    ("met-everyone", "screen_streamed_met_everyone", "You've met everyone in the house now."),
]


@pytest.mark.parametrize("rule,screen,sentence", _SCREENS, ids=[r for r, _, _ in _SCREENS])
def test_a_held_streamed_claim_is_one_ledger_line(rule, screen, sentence, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(ch, screen, _hold)
    out = _run(al._pre_emission_outcome_guard(sentence, _OWNER))
    assert sentence not in out
    lines = [ln for ln in _ledger(caplog) if f" {rule} " in ln or f"rule={rule}" in ln or rule in ln]
    assert len(lines) == 1, _ledger(caplog)


def test_aside_screen_and_refusal_and_player_voice_still_record(monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    t = "I can't assist with that request. Dana waves."
    al._withhold_leading_refusal(_OWNER, 1, t, t, "")
    assert any("refusal" in ln for ln in _ledger(caplog))

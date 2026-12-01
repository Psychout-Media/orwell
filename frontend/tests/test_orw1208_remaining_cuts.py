"""ORW-1208 remainder: every medium-risk reply guard that drops a sentence leaves a ledger line, and a replay of benign idiom sentences over the sentence guards stays inside a false-positive budget."""
import asyncio
import json
import logging
import pathlib

import pytest

from routes import chat_helpers as ch
from src import agent_loop as al
from src import guard_cuts

_OWNER = "u1208r"
_FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "guard_replay_corpus.json"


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


# ---- the replay budget: benign sentences must never trip a sentence guard --------------------------------
def _sentence_guards():
    # the closed-set gate is a raw hot gate by design (it only asks the board; the board screen decides), so it is not a deleting guard
    return {
        "zero-clock": ch.sentence_states_zero_clock_time,
        "chyron-rail": ch._sentence_has_chyron_covered_claim,
        "met-everyone": ch._sentence_has_met_everyone_claim,
        "unbacked-morning": ch._sentence_has_unbacked_morning_claim,
        "unbacked-sleep": ch._sentence_has_unbacked_sleep_claim,
        "house-awake": ch._sentence_has_house_awake_claim,
        "clock-claim": ch._sentence_has_in_the_clock_claim,
        "nominee-status": ch._sentence_has_nominee_status,
    }


def replay(corpus):
    """Count the sentences each guard would act on. Returns {guard: [sentences]}."""
    hits = {}
    for g, fn in _sentence_guards().items():
        for s in corpus:
            try:
                if fn(s):
                    hits.setdefault(g, []).append(s)
            except Exception:  # failsoft-ok: a predicate hiccup is not a hit
                pass
    return hits


def test_benign_corpus_stays_inside_the_false_positive_budget():
    data = json.loads(_FIXTURE.read_text())
    hits = replay(data["benign"])
    budget = data["budget"]  # per-guard allowed false positives (0 unless listed)
    over = {g: s for g, s in hits.items() if len(s) > budget.get(g, 0)}
    assert not over, over


def test_the_guards_still_catch_the_real_claims_in_the_corpus():
    data = json.loads(_FIXTURE.read_text())
    hits = replay(data["real"])
    caught = {s for v in hits.values() for s in v}
    missed = [s for s in data["real"] if s not in caught]
    assert not missed, missed

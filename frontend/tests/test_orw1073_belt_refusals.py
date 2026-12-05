"""ORW-1073: a belt's miss is split into "the extraction found nothing" and "the engine refused what it found". Names and counts only; no live model."""
import importlib
import inspect
import re

al = importlib.import_module("src.agent_loop")
ledger = importlib.import_module("src.orwell_sync_ledger")


def _reset():
    ledger._BELT_ATTEMPTS.clear()
    ledger._BELT_APPLIED.clear()
    ledger._BELT_REFUSED.clear()


def test_a_refusal_is_a_miss_the_engine_caused_and_the_rest_found_nothing():
    _reset()
    for _ in range(5):
        ledger.note_belt_attempt("auto-trade-secret")
    ledger.note_belt_fire("p", "auto-trade-secret")
    ledger.note_belt_refused("auto-trade-secret")
    ledger.note_belt_refused("auto-trade-secret")
    row = ledger.get_belt_precision()["auto-trade-secret"]
    assert row == {"attempts": 5, "applied": 1, "missed": 4, "refused": 2, "foundNothing": 2}
    _reset()


def test_refusals_never_exceed_misses():
    _reset()
    ledger.note_belt_attempt("auto-expose-secret")
    for _ in range(3):
        ledger.note_belt_refused("auto-expose-secret")
    row = ledger.get_belt_precision()["auto-expose-secret"]
    assert row["refused"] == 1 and row["foundNothing"] == 0
    _reset()


def test_the_prefetch_pass_does_not_count_a_refusal():
    _reset()
    tok = al._BELT_EXTRACT_ONLY.set(True)
    try:
        al._note_belt_refused("auto-expose-secret")
    finally:
        al._BELT_EXTRACT_ONLY.reset(tok)
    assert ledger._BELT_REFUSED == {}
    _reset()


def test_the_three_belts_that_meet_an_engine_refusal_note_it():
    for fn, name in ((al._auto_expose_secret, "auto-expose-secret"), (al._auto_trade_secret, "auto-trade-secret"), (al._auto_answer_deal_offer, "auto-answer-deal-offer")):
        assert re.search(r'_note_belt_refused\("%s"\)' % name, inspect.getsource(fn)), name

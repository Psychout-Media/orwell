"""ORW-1303 (TC-4.3): a keyword hit only NOMINATES a sentence and asks a question; the engine snapshot answers; only a 'yes, contradiction' cuts. An unanswerable question
(engine unreadable) never becomes a cut. Roles only; stubbed engine."""
import ast
import asyncio
import importlib
import pathlib

import pytest

chat_helpers = importlib.import_module("routes.chat_helpers")
orwell_engine = importlib.import_module("src.orwell_engine")
agent_loop = importlib.import_module("src.agent_loop")
_SRC = pathlib.Path(agent_loop.__file__)

_USER = "u-orw1303"
_EVICTION_SENTENCE = "After the vote, one houseguest is evicted from the house."
_BEFORE = {"week": 4, "phase": "eviction", "pending": None, "hoh": "npc:1", "noms": ["npc:2", "npc:3"], "vetoHolder": None, "vetoUsed": False, "evicted": 2, "finished": False}


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


@pytest.fixture(autouse=True)
def _clean():
    for d in (chat_helpers._LAST_BEAT_SIG, chat_helpers._DESYNC_REGROUND):
        d.pop(_USER, None)
    yield
    for d in (chat_helpers._LAST_BEAT_SIG, chat_helpers._DESYNC_REGROUND):
        d.pop(_USER, None)


def _board(monkeypatch, *, evicted, raises=False):
    house = [{"id": "player", "status": "active"}] + [{"id": f"npc:{100 + i}", "status": "evicted"} for i in range(evicted)] + [{"id": "npc:2", "status": "active"}]

    async def status(user=None):
        if raises:
            raise RuntimeError("engine unreadable")
        return {"week": 4, "phase": "eviction", "hoh": {"id": "npc:1"}, "nominees": [{"id": "npc:2"}, {"id": "npc:3"}], "veto": {"holder": None, "used": False, "players": []}, "pending": None, "beatSeq": 7}

    async def state(user=None, **kw):
        if raises:
            raise RuntimeError("engine unreadable")
        return {"week": 4, "phase": "eviction", "finished": False, "house": house, "beatSeq": 7}
    monkeypatch.setattr(orwell_engine, "game_status", status)
    monkeypatch.setattr(orwell_engine, "get_game_state", state)


def test_a_pattern_hit_the_engine_backs_changes_nothing(monkeypatch):
    chat_helpers._LAST_BEAT_SIG[_USER] = dict(_BEFORE)
    _board(monkeypatch, evicted=3)  # the eviction really committed
    text = "The house gathers, tense and quiet. " + _EVICTION_SENTENCE + " Outside the wind picks up."
    assert chat_helpers._sentence_has_chyron_covered_claim(_EVICTION_SENTENCE)  # the pattern fires: the old rail would cut
    assert _run(agent_loop._pre_emission_outcome_guard(text, _USER)) == text


def test_an_unreadable_engine_cuts_nothing(monkeypatch):
    chat_helpers._LAST_BEAT_SIG[_USER] = dict(_BEFORE)
    _board(monkeypatch, evicted=2, raises=True)
    text = "The house gathers. " + _EVICTION_SENTENCE + " Outside the wind picks up."
    assert _run(agent_loop._pre_emission_outcome_guard(text, _USER)) == text


def test_a_yes_contradiction_still_cuts_that_sentence_only(monkeypatch):
    chat_helpers._LAST_BEAT_SIG[_USER] = dict(_BEFORE)
    _board(monkeypatch, evicted=2)  # nothing committed
    text = "The house gathers. " + _EVICTION_SENTENCE + " Outside the wind picks up."
    out = _run(agent_loop._pre_emission_outcome_guard(text, _USER))
    assert "is evicted" not in out and "The house gathers." in out and "wind picks up" in out


_CLOCK = {"timeOfDay": "afternoon", "clockLabel": "2:00pm, Day 3"}


@pytest.mark.parametrize("sentence,status,kept", [
    ("It is 2:10pm and the kitchen is quiet.", _CLOCK, True),   # agrees with the engine clock
    ("It is 7:00am and the kitchen is quiet.", _CLOCK, False),  # the engine clock says otherwise
    ("It is 7:00am and the kitchen is quiet.", None, True),     # engine unreadable: the remedy, not a cut
    ("It is a quarter past eight and the kitchen is quiet.", _CLOCK, True),  # cannot be read as a time: not a yes
])
def test_a_zero_clock_hit_is_cut_only_on_a_contradiction(monkeypatch, sentence, status, kept):
    async def gs(*a, **k):
        if status is None:
            raise RuntimeError("engine unreadable")
        return dict(status)
    monkeypatch.setattr(orwell_engine, "game_status", gs)
    assert _run(chat_helpers.screen_streamed_zero_clock(_USER, sentence, report=[])) is kept


def _awaits_screen(test):
    return any(isinstance(n, ast.Await) and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Attribute) and n.value.func.attr.startswith("screen_") for n in ast.walk(test))


def _mentions_engine_computed_set(test):
    return any(isinstance(n, ast.Name) and n.id.startswith(("_ann", "_drop_blank")) for n in ast.walk(test))  # the announcement spans are computed from the engine clock before the loop


def test_no_cut_site_in_the_pre_emission_guard_acts_on_a_pattern_without_an_engine_lookup():
    """Static: every `continue` (a cut) inside `_pre_emission_outcome_guard` sits under an `if` that awaits an engine-backed `screen_*` (or tests the engine-computed announcement spans)."""
    tree = ast.parse(_SRC.read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_pre_emission_outcome_guard")
    parents = {}
    for p in ast.walk(fn):
        for c in ast.iter_child_nodes(p):
            parents[c] = p
    bad = []
    for n in ast.walk(fn):
        if not isinstance(n, ast.Continue):
            continue
        ok, cur = False, n
        while cur in parents:
            cur = parents[cur]
            if isinstance(cur, ast.If) and (_awaits_screen(cur.test) or _mentions_engine_computed_set(cur.test)):
                ok = True
                break
        if not ok:
            bad.append(n.lineno)
    assert not bad, f"cut sites acting on a pattern with no engine lookup at lines {bad}"

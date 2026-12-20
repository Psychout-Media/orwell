"""ORW-1249 one check S10 (part three): the knowledge wall's manifest is part of the check's one read, so a promoted `knowledge-wall` rule turns a leak into a rewrite instead of a dropped
sentence (ORW-1304 / TC-4.5 criteria 1 to 3), and the rule fails closed: a check in which it could not judge never shows the draft. Count mode (today) keeps the wall cutting. Roles and
invented names and an invented sealed phrase only."""
import asyncio

import pytest

import src.agent_tools  # noqa: F401  (import order: agent_tools before routes.chat_helpers)
from test_one_check_wired import _on, _rw  # noqa: F401
from test_one_check_wired_review import _drive2
from test_orw408_sentence_rewrite import CLEAN_A

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off"), pytest.mark.usefixtures("knowledge_rules_count_only")]  # ORW-1304: count mode vs promoted; the shipped default is in test_orw1304_secret_rules_live.py

OWNER = "o-s10w"
SEALED = "the lighthouse keeper debt"
LEAK = 'Ana Reed leans in and whispers, "I know about the lighthouse keeper debt."'
BIO = 'Ana Reed leans in and says, "I grew up two blocks from the harbor."'
CLEAN_RW = "Ana Reed shrugs and pours the coffee."


@pytest.fixture(autouse=True)
def _clean():
    from routes import chat_helpers as ch
    from src import guard_cuts, one_check
    one_check.reset_registry()
    guard_cuts.reset_for_tests()
    for o in (OWNER, "oc2r"):
        ch._KW_SEALED_CACHE.pop(ch._kw_key(o), None)
    yield
    one_check.reset_registry()
    guard_cuts.reset_for_tests()
    for o in (OWNER, "oc2r"):
        ch._KW_SEALED_CACHE.pop(ch._kw_key(o), None)
    with one_check._lock:
        one_check._SIDE_READERS.clear()


def _fact():
    from routes import chat_helpers as ch
    return {"content": SEALED, "knownTo": [], "signatures": ch._sealed_signatures(SEALED)}


def _names(monkeypatch):
    from routes import chat_helpers as ch
    monkeypatch.setattr(ch, "_kw_active_names", lambda user: ["Ana Reed", "Bo Lane"])


def _ctx(side, owner=OWNER):
    from src import one_check
    from src.one_check_rules import knowledge
    knowledge.register()
    calls = []

    async def read_sealed(o):
        calls.append(o)
        if isinstance(side, Exception):
            raise side
        return side
    ctx = one_check.CheckContext(owner, "game", reader=lambda o: {"phase": "social", "beatSeq": 4}, side_readers={knowledge.SIDE: read_sealed})
    return ctx, calls


def _promote():
    from src import one_check
    one_check.RULE_MODES["knowledge-wall"] = one_check.MODE_FINDING


# ---- the one read ------------------------------------------------------------------------------------------------------------------------------------

def test_the_manifest_is_read_once_with_the_state_and_never_again(monkeypatch):
    from src import one_check
    _names(monkeypatch)
    ctx, calls = _ctx([_fact()])
    asyncio.run(one_check.run_check(ctx, "The kitchen hums. " + LEAK))
    asyncio.run(one_check.run_check(ctx, BIO, attempt=1))
    assert ctx.reads == 1 and calls == [OWNER]


def test_the_default_reader_registers_the_manifest_side_read():
    from src import one_check
    from src.one_check_rules import knowledge
    knowledge.register()
    assert knowledge.SIDE in one_check._SIDE_READERS
    assert one_check.CheckContext(OWNER)._side_readers is None  # the default reader runs the registered side reads
    assert one_check.CheckContext(OWNER, reader=lambda o: {})._side_readers == {}  # a test reader runs none unless given


# ---- ORW-1304 criteria 1 and 2 (unit) ---------------------------------------------------------------------------------------------------------------

def test_criterion_1_a_houseguest_stating_a_sealed_fact_fails_the_check_naming_the_sentence(monkeypatch):
    from src import one_check
    _names(monkeypatch)
    ctx, _ = _ctx([_fact()])
    _promote()
    res = asyncio.run(one_check.run_check(ctx, "The kitchen hums. " + LEAK))
    assert res.result == one_check.RESULT_FINDINGS
    assert [(f.rule, f.sentence) for f in res.findings] == [("knowledge-wall", LEAK)] and "Ana Reed" in res.findings[0].sentence


def test_criterion_2_a_houseguests_own_public_line_passes(monkeypatch):
    from src import one_check
    _names(monkeypatch)
    ctx, _ = _ctx([_fact()])
    _promote()
    assert asyncio.run(one_check.run_check(ctx, BIO)).result == one_check.RESULT_PASS


def test_the_rule_never_sees_fewer_speakers_than_the_wall(monkeypatch):
    from src import one_check
    from src.one_check_rules import scene
    _names(monkeypatch)
    monkeypatch.setattr(scene, "live_signature", lambda s: None)  # the snapshot gives no roster; the wall's own still does
    ctx, _ = _ctx([_fact()])
    _promote()
    assert asyncio.run(one_check.run_check(ctx, LEAK)).findings


# ---- fail closed -----------------------------------------------------------------------------------------------------------------------------------

def test_an_unreadable_manifest_with_nothing_read_before_is_a_rule_error_and_blocks_a_pass_only_when_promoted(monkeypatch):
    from src import one_check
    _names(monkeypatch)
    ctx, _ = _ctx(RuntimeError("down"))
    res = asyncio.run(one_check.run_check(ctx, BIO))
    assert "knowledge-wall" in res.errors and not one_check.fail_closed_error(res)  # count mode: today's wall still cuts, nothing blocks
    ctx, _ = _ctx(RuntimeError("down"))
    _promote()
    res = asyncio.run(one_check.run_check(ctx, BIO))
    assert res.result == one_check.RESULT_PASS and one_check.fail_closed_error(res)


def test_an_unreadable_manifest_falls_back_to_the_walls_last_good_manifest(monkeypatch):
    from routes import chat_helpers as ch
    from src import one_check
    _names(monkeypatch)
    ch._KW_SEALED_CACHE[ch._kw_key(OWNER)] = (0.0, [_fact()])
    ctx, _ = _ctx(RuntimeError("down"))
    _promote()
    res = asyncio.run(one_check.run_check(ctx, LEAK))
    assert not res.errors and [f.rule for f in res.findings] == ["knowledge-wall"]


def test_check_turn_never_passes_a_draft_the_promoted_wall_could_not_judge(monkeypatch):
    from src import one_check_turn as oct
    from src.one_check_rules import knowledge
    _names(monkeypatch)
    real = knowledge.register

    def reg():
        real()
        _promote()
    monkeypatch.setattr(knowledge, "register", reg)

    async def down(o):
        raise RuntimeError("down")
    monkeypatch.setattr(knowledge, "_read_manifest", down)
    rewrites = []

    async def rw(msgs):
        rewrites.append(msgs)
        return CLEAN_RW
    v = asyncio.run(oct.check_turn(OWNER, BIO, messages=[{"role": "user", "content": "hi"}], rewrite=rw, reader=None))
    assert v.result in ("plain", "pause") and v.result != "pass" and not rewrites
    assert v.text is None or BIO not in v.text


# ---- the wall defers only when the check judges a promoted rule -------------------------------------------------------------------------------------

@pytest.mark.parametrize("oc_defer,promote,kept", [(False, False, False), (True, False, False), (False, True, False), (True, True, True)])
def test_the_wall_cuts_unless_the_check_judges_a_promoted_rule(monkeypatch, oc_defer, promote, kept):
    from routes import chat_helpers as ch
    from src import agent_loop
    from src.one_check_rules import knowledge
    _names(monkeypatch)
    knowledge.register()
    if promote:
        _promote()

    async def sealed(user):
        return [_fact()]
    monkeypatch.setattr(ch, "fetch_sealed_from_house", sealed)
    out = asyncio.run(agent_loop._knowledge_wall_guard("The kitchen hums. " + LEAK, OWNER, oc_defer=oc_defer))
    assert (SEALED in out) is kept


# ---- ORW-1304 criterion 3: the real loop with a stub narrator ---------------------------------------------------------------------------------------

def _loop(monkeypatch, promote, rewrite_reply):
    from src import orwell_engine as oe
    from src.one_check_rules import knowledge
    _on(monkeypatch)
    _names(monkeypatch)
    if promote:
        real = knowledge.register

        def reg():
            real()
            _promote()
        monkeypatch.setattr(knowledge, "register", reg)

    async def sealed(user=None):
        return [{"content": SEALED, "knownTo": []}]

    async def scoped(user=None):
        return []
    monkeypatch.setattr(oe, "sealed_from_house", sealed)
    monkeypatch.setattr(oe, "knowledge_scope_manifest", scoped)
    calls = _rw(monkeypatch, rewrite_reply)
    shown, _chunks, _ = _drive2(monkeypatch, [{"deltas": [CLEAN_A, LEAK]}])
    return shown, calls


def test_criterion_3_a_promoted_wall_rewrites_a_sealed_quote_and_the_shown_reply_has_none_of_it(monkeypatch):
    shown, calls = _loop(monkeypatch, True, CLEAN_RW)
    assert len(calls) == 1 and CLEAN_RW in shown, (calls, shown)
    assert SEALED not in shown and "whispers" not in shown


def test_a_rewrite_that_still_leaks_becomes_the_plain_line_never_the_leak(monkeypatch):
    shown, calls = _loop(monkeypatch, True, LEAK)
    assert len(calls) == 2 and SEALED not in shown and shown.strip()  # ORW-1737: one more rewrite before the plain line (TC-4.2 amended)


def test_in_count_mode_the_wall_still_drops_the_sentence_and_nothing_is_rewritten(monkeypatch):
    shown, calls = _loop(monkeypatch, False, CLEAN_RW)
    assert not calls and SEALED not in shown

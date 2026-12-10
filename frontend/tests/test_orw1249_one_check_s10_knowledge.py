"""ORW-1249 one check S10: the knowledge wall is a rule of the one check, in COUNT mode with a content-free correction (speakers from the snapshot's board and the wall's own roster). In count
mode the wall keeps cutting; the deferral to a promoted rule lives in the agent loop's guard wrapper, never in the wall's screen (see test_orw1249_one_check_s10_wall_in_check.py). Invented names and
an invented sealed phrase."""
import asyncio

import pytest

pytestmark = pytest.mark.usefixtures("knowledge_rules_count_only")  # ORW-1304: these pin the count-mode shapes; the rules are live by default (test_orw1304_secret_rules_live.py)

import src.agent_tools  # noqa: F401  (import order: agent_tools before routes.chat_helpers)

OWNER = "o-s10k"
BOARD = {"phase": "hoh-competition", "activeNames": ["Nova Quill", "Rook Vale"]}
LEAK = 'Nova Quill leans in and whispers, "I know about the lighthouse keeper debt."'


@pytest.fixture(autouse=True)
def _clean():
    from routes import chat_helpers as ch
    from src import one_check
    one_check.reset_registry()
    ch._KW_SEALED_CACHE.pop(ch._kw_key(OWNER), None)
    yield
    one_check.reset_registry()
    ch._KW_SEALED_CACHE.pop(ch._kw_key(OWNER), None)


def _manifest():
    from routes import chat_helpers as ch
    ch._KW_SEALED_CACHE[ch._kw_key(OWNER)] = (0.0, [{"content": "x", "knownTo": [], "signatures": [ch._kw_content_norm("the lighthouse keeper debt")]}])


def _check(text, monkeypatch, board=BOARD):
    from src import one_check
    from src.one_check_rules import knowledge, scene
    knowledge.register()
    monkeypatch.setattr(scene, "live_signature", lambda s: board)
    ctx = one_check.CheckContext(OWNER, "game", reader=lambda o: {"phase": "hoh-competition", "beatSeq": 4})
    res = asyncio.run(one_check.run_check(ctx, text))
    assert ctx.reads == 1 and not res.findings
    return [(c.rule, c.sentence) for c in res.counted]


def test_registers_in_count_mode_with_the_content_free_kind():
    from src import one_check
    from src.one_check_rules import knowledge, register_all
    register_all()
    assert one_check.rule_mode(knowledge.RULE) == one_check.MODE_COUNT  # this file's fixture: out of the go-live list
    assert all(one_check.RULE_MODES[r] == one_check.MODE_COUNT for r in knowledge.RULES)  # the table; ORW-1304 makes them act through the go-live list
    assert one_check.WHITELIST["knowledge"] == ()


def test_a_houseguest_voicing_a_sealed_fact_is_counted(monkeypatch):
    _manifest()
    assert _check("The kitchen hums. " + LEAK, monkeypatch) == [("knowledge-wall", LEAK)]


def test_the_players_own_recollection_is_not_a_leak(monkeypatch):
    _manifest()
    assert not _check("The lighthouse keeper debt sits in your memory.", monkeypatch)


def test_no_manifest_in_memory_or_no_roster_counts_nothing(monkeypatch):
    assert not _check(LEAK, monkeypatch)
    _manifest()
    assert not _check(LEAK, monkeypatch, board=None)


def test_the_wall_screen_itself_has_no_deferral_the_guard_wrapper_holds_it():
    import inspect
    from routes import chat_helpers as ch
    assert "_oc_defers" not in inspect.getsource(ch.screen_knowledge_wall)


# ── S10, part two: the invented-confession (N-17) and tell-faithfulness (A50) screens as count rules, through report mode ── #

def _check_rules(text, owner, player_msg=""):
    from src import one_check
    from src.one_check_rules import knowledge
    knowledge.register()
    ctx = one_check.CheckContext(owner, "game", reader=lambda o: {"phase": "social", "beatSeq": 5})
    ctx.player_msg = player_msg
    res = asyncio.run(one_check.run_check(ctx, text))
    assert ctx.reads == 1 and not res.findings
    return [(c.rule, c.sentence) for c in res.counted]


def test_an_invented_confession_is_counted_and_nothing_is_ledgered(monkeypatch):
    from routes import chat_helpers as ch
    from src import orwell_engine as oe, orwell_sync_ledger as led
    u = "o-s10c"
    ch._GAME_WAS_ACTIVE.add(u)
    oe.clear_disclosure_turn(u)
    fired = []
    monkeypatch.setattr(led, "note_belt_fire", lambda *a, **k: fired.append(a))
    line = 'KV— "I\'ve never told anyone this. Before the show I did eighteen months in prison for fraud."'
    hits = _check_rules("The pool is still.\n" + line, u)
    assert [r for r, _ in hits] and all(r == "invented-confession" for r, _ in hits)
    assert not fired
    assert not _check_rules('AB— "Honestly, I\'m tired. Long night, too much champagne."', u)


def test_a_tell_contradiction_is_counted_and_an_agreeing_one_is_not(monkeypatch):
    from src import orwell_engine as oe
    u = "o-s10t"
    monkeypatch.setitem(oe._TELLS_TURN, u, {"Alex": ["withdrawn"]})
    assert _check_rules("Alex is beaming across the room. Alex nods.", u) == [("tell-faithfulness", "Alex is beaming across the room.")]
    assert not _check_rules("Alex is withdrawn, tearful.", u)


def test_the_screens_in_report_mode_change_no_state(monkeypatch):
    from routes import chat_helpers as ch
    from src import orwell_engine as oe, orwell_sync_ledger as led
    fired = []
    monkeypatch.setattr(led, "note_belt_fire", lambda *a, **k: fired.append(a))
    monkeypatch.setitem(oe._TELLS_TURN, "o-s10r", {"Alex": ["withdrawn"]})
    _t, ops = ch.screen_tell_faithfulness("o-s10r", "Alex is beaming.", report=True)
    assert ops and not fired
    _t, ops = ch.screen_tell_faithfulness("o-s10r", "Alex is beaming.")
    assert ops and fired

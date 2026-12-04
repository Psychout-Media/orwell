"""ORW-1249 one check S10: the knowledge wall is a rule of the one check, in COUNT mode with a content-free correction. It reads the wall's own manifest from memory and the speakers from the
snapshot's board; it makes no read of its own. The wall keeps cutting even when the rule is promoted (a missed leak is a Vault-Wall failure). Invented names and an invented sealed phrase."""
import asyncio

import pytest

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
    assert one_check.rule_mode(knowledge.RULE) == one_check.MODE_COUNT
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


def test_the_wall_has_no_deferral_to_the_check():
    import inspect
    from routes import chat_helpers as ch
    assert "_oc_defers" not in inspect.getsource(ch.screen_knowledge_wall)

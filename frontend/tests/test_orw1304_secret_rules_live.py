"""ORW-1304 (TC-4.5): no houseguest ever says a secret they do not know, and no reply leaks sealed content. The one check's three S10 rules are live by default
(`game_one_check_go_live_rules`): a sealed fact in a houseguest's mouth (`knowledge-wall`), an invented first-person confession (`invented-confession`) and carriage narrated
against the engine's tell (`tell-faithfulness`) each make the whole held reply be written again; the stream screens that dropped or replaced a line stand down while the check
judges. Driven through the real `stream_agent_loop` with a stub narrator, rewrite and engine. Taking a rule out of the go-live list is its rollback (the old screen acts again).
Invented names and an invented sealed phrase only."""
import asyncio

import pytest

import src.agent_tools  # noqa: F401  (import order: agent_tools before routes.chat_helpers)
from test_orw1249_one_check_s10_wall_in_check import CLEAN_RW, SEALED, _loop
from test_orw1235_whole_reply import _REDO, _run as _run_1235
from src import one_check

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off")]

RULES = ("knowledge-wall", "invented-confession", "tell-faithfulness")
_OPEN = "Ana Reed wipes down the counter. "
CONFESSION = 'Ana Reed— "I\'ve never told anyone this. Before the show I did eighteen months in prison for fraud." '
TELL = "Ana Reed is beaming across the room. "


@pytest.fixture(autouse=True)
def _clean():
    from routes import chat_helpers as ch
    from src import orwell_engine as oe
    oe._TELLS_TURN.clear()
    yield
    oe._TELLS_TURN.clear()
    one_check.reset_registry()
    with one_check._lock:
        one_check._SIDE_READERS.clear()
    for o in ("o-s10w", "oc2r", "orw408"):
        ch._KW_SEALED_CACHE.pop(ch._kw_key(o), None)


@pytest.fixture(autouse=True)
def _reading_call_off(monkeypatch):
    """ORW-1300: the narrator's own turn is scripted with a stub model (the reading-call-off path)."""
    monkeypatch.setenv("ORWELL_READING_CALL", "0")


def _run(monkeypatch, scripts, redo):
    """The 1235 driver with the one check's own rewrite call stubbed: it answers `redo` and records the messages it was given."""
    from src import agent_loop as al
    asked = []

    async def fake_rewrite(msgs, *a, **k):
        asked.append(msgs)
        return redo
    monkeypatch.setattr(al, "_one_check_rewrite_text", fake_rewrite)
    shown, _cont, _stored = _run_1235(monkeypatch, scripts, redo)
    return shown, asked


def test_the_three_rules_are_live_by_default():
    from src.settings import DEFAULT_SETTINGS
    assert all(r in DEFAULT_SETTINGS["game_one_check_go_live_rules"] for r in RULES)
    assert all(r in one_check.go_live_rules() for r in RULES)
    assert "knowledge-wall" in one_check.FAIL_CLOSED_RULES  # an unjudged reply never reaches the player


# criterion 3, with the shipped default (no promotion by the test): a sealed quote is rewritten and the shown reply has none of it
def test_by_default_a_sealed_quote_is_rewritten_and_the_shown_reply_has_none_of_it(monkeypatch):
    shown, calls = _loop(monkeypatch, False, CLEAN_RW)
    assert len(calls) == 1 and CLEAN_RW in shown, (calls, shown)
    assert SEALED not in shown and "whispers" not in shown


def test_by_default_an_invented_confession_is_rewritten_not_replaced_by_a_deflection(monkeypatch):
    from routes import chat_helpers as ch
    from src import orwell_engine as oe
    ch._GAME_WAS_ACTIVE.add("orw408")
    oe.clear_disclosure_turn("orw408")
    shown, asked = _run(monkeypatch, [_OPEN, CONFESSION], _REDO)
    assert "prison" not in shown and not any(d in shown for d in ch._CONFESSION_DEFLECTIONS)
    assert shown.strip() == _REDO and len(asked) == 1


def test_by_default_carriage_against_the_engines_tell_is_rewritten(monkeypatch):
    from src import orwell_engine as oe
    oe._TELLS_TURN["orw408"] = {"Ana Reed": ["withdrawn"]}
    shown, asked = _run(monkeypatch, [_OPEN, TELL], _REDO)
    assert "beaming" not in shown and shown.strip() == _REDO and len(asked) == 1


@pytest.mark.parametrize("promoted,oc_defer,replaced", [(True, True, False), (True, False, True), (False, True, True)])
def test_the_confession_and_tell_screens_stand_down_only_while_the_check_judges_a_promoted_rule(monkeypatch, promoted, oc_defer, replaced):
    from routes import chat_helpers as ch
    from src import agent_loop as al
    from src import orwell_engine as oe
    ch._GAME_WAS_ACTIVE.add("o1304")
    oe.clear_disclosure_turn("o1304")
    oe._TELLS_TURN["o1304"] = {"Ana Reed": ["withdrawn"]}
    if not promoted:
        real = one_check.go_live_rules
        monkeypatch.setattr(one_check, "go_live_rules", lambda: tuple(r for r in real() if r not in RULES))
    text = CONFESSION.strip() + "\n" + TELL.strip()
    out, ops = asyncio.run(al._confession_guard(text, "o1304", None, oc_defer=oc_defer))
    assert bool(ops) is replaced and (("prison" in out and "beaming" in out) is not replaced)


def test_rollback_without_the_rules_in_the_go_live_list_nothing_is_rewritten(monkeypatch):
    """The rollback is main before this change: nothing is rewritten. Under the hold (the default) the old N-17 screen's replacement never reached the held reply either, so the
    invented confession was shown (found while building this; the default-path test above is red on that main)."""
    from routes import chat_helpers as ch
    from src import orwell_engine as oe
    real = one_check.go_live_rules
    monkeypatch.setattr(one_check, "go_live_rules", lambda: tuple(r for r in real() if r not in RULES))
    ch._GAME_WAS_ACTIVE.add("orw408")
    oe.clear_disclosure_turn("orw408")
    shown, asked = _run(monkeypatch, [_OPEN, CONFESSION], _REDO)
    assert not asked and shown.strip() != _REDO

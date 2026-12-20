"""ORW-1491 (first cut): a turn a card owns sends the storyteller without the tools the reading would own; every other kind of turn is unchanged, and a tool the storyteller names that was not sent is counted."""
import pytest

from routes import chat_helpers as ch
from src import agent_loop as al
from src import reading_turn as rt
from src.agent_tools import GAME_TOOL_KEEP, NARRATOR_READING_OWNED_TOOLS

OWNER = "role-owner"
#: every kind of card the engine opens (the framing key's 4th member); each is a beat class the gate is tested for
CARD_KINDS = ("comp-round", "nominate", "veto-use", "veto-replacement", "eviction-vote", "goodbye-message", "finale-question", "deal-offer")
KEPT_ON_A_CARD_TURN = {"submitDecision", "runCompetition", "recordInteraction"}


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    for k in ("ORWELL_WORLD_FIRST", "ORWELL_READING_CALL", "ORWELL_PROSE_TOOLLESS", "ORWELL_CARD_TURN_TOOLLESS"):
        monkeypatch.setenv(k, "1")
    monkeypatch.delenv("ORWELL_FLAGS_OFF", raising=False)
    rt.clear()
    ch._LAST_FRAMED_BEAT_KEY.pop(OWNER, None)
    yield
    ch._LAST_FRAMED_BEAT_KEY.pop(OWNER, None)
    rt.clear()


def _frame(kind=None):
    ch._LAST_FRAMED_BEAT_KEY[OWNER] = (1, "veto", "m", kind) if kind else (1, "veto", "m")


@pytest.mark.parametrize("kind", CARD_KINDS)
def test_a_card_turn_drops_the_reading_owned_tools_and_keeps_every_other(kind):
    _frame(kind)
    rt.start_turn(OWNER)                                   # a card opens: nothing was read for this turn
    out = al._narrator_game_allowed(frozenset(GAME_TOOL_KEEP), OWNER)
    dropped = set(GAME_TOOL_KEEP) - set(out)
    assert {"moveTo", "makeDeal"} <= dropped and "recordInteraction" not in dropped                # more than the advance strip: the 20-odd reading-owned tools
    assert dropped <= (NARRATOR_READING_OWNED_TOOLS - KEPT_ON_A_CARD_TURN)
    assert KEPT_ON_A_CARD_TURN & set(GAME_TOOL_KEEP) <= set(out)
    assert set(GAME_TOOL_KEEP) - NARRATOR_READING_OWNED_TOOLS <= set(out)   # reads and the rest never leave


def test_a_turn_with_no_card_open_keeps_them_when_nothing_was_read():
    _frame(None)
    rt.start_turn(OWNER)
    out = al._narrator_game_allowed(frozenset(GAME_TOOL_KEEP), OWNER)
    assert NARRATOR_READING_OWNED_TOOLS & set(GAME_TOOL_KEEP) - {"advanceGame"} <= set(out)


@pytest.mark.parametrize("kind", CARD_KINDS)
def test_a_failed_reading_keeps_the_tools_even_with_a_card_open(kind):
    _frame(kind)
    rt.start_turn(OWNER)
    rt._mark(OWNER, {"outcome": "fallback:unsupported"})
    out = al._narrator_game_allowed(frozenset(GAME_TOOL_KEEP), OWNER)
    assert NARRATOR_READING_OWNED_TOOLS & set(GAME_TOOL_KEEP) - {"advanceGame"} <= set(out)


def test_the_rollback_switch_restores_the_old_set(monkeypatch):
    _frame("nominate")
    rt.start_turn(OWNER)
    monkeypatch.setenv("ORWELL_CARD_TURN_TOOLLESS", "0")
    out = al._narrator_game_allowed(frozenset(GAME_TOOL_KEEP), OWNER)
    assert NARRATOR_READING_OWNED_TOOLS & set(GAME_TOOL_KEEP) - {"advanceGame"} <= set(out)


def test_a_dropped_tool_the_storyteller_names_is_counted_and_not_ignored():
    _frame("nominate")
    rt.start_turn(OWNER)
    before = al.tools_not_sent_total()
    calls = [{"name": "moveTo", "arguments": {}}, {"name": "getGameState", "arguments": {}}]
    out = al._note_unsent_tool_calls(calls, None, owner=OWNER)[0]
    assert out == calls                                      # counted, never swallowed: the model's wish is the signal
    assert al.tools_not_sent_total() == before + 1


def test_nothing_is_counted_on_a_turn_that_dropped_nothing():
    _frame(None)
    rt.start_turn(OWNER)
    before = al.tools_not_sent_total()
    al._note_unsent_tool_calls([{"name": "moveTo", "arguments": {}}], None, owner=OWNER)
    assert al.tools_not_sent_total() == before

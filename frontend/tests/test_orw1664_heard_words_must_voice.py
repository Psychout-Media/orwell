"""ORW-1664 (TC-2.9): the picked phrase echo (ORW-52 slice 2) is a must-voice item under the one check: when the world block says a houseguest was picked to use the player's own words back, a reply that
never carries those words is rewritten once (mode once, never the plain line). The note names the houseguest and never prints the words. Real game-turn loop with a stubbed narrator and rewrite call; invented names only."""
import pytest

from test_a2_presence_wall import _house, _state
from test_one_check_wired import _clean, _on, _run, _rw  # noqa: F401
from src.one_check_rules import must_voice as mv

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off"), pytest.mark.usefixtures("converted_rules_promoted")]

ANA, BO = "Ana Reed", "Bo Lane"
WORDS = "I would rather lose the veto than let anyone see my real plan this week."
BOARD = dict(_state("living-room", present=[ANA], house=_house(active=[ANA, BO])), beatSeq=3)
VOICED = f'{ANA} leans on the counter. "I would rather lose the veto than let anyone see my real plan this week," she says, watching you.'


def _items(monkeypatch, item=True):
    from src import world_first_turn as wft
    monkeypatch.setattr(wft, "heard_words_item", lambda owner: {"name": ANA, "words": WORDS} if item else None)
    monkeypatch.setattr(wft, "hoh_room_items", lambda owner: None)
    monkeypatch.setattr(wft, "must_voice_items", lambda owner: [])
    monkeypatch.setattr(wft, "must_voice_names", lambda owner: (set(), set()))


@pytest.mark.parametrize("text,unvoiced", [
    (VOICED, False),
    ('Ana says, "I would rather lose the veto, than let anyone see my real plan this week!"', False),   # punctuation and quotes do not matter
    ("Ana says she would rather lose the veto than show her plan.", True),                              # changed words are not the words
    ("Ana hums.", True),
])
def test_the_words_are_voiced_only_when_carried_word_for_word(text, unvoiced):
    assert mv.heard_words_unvoiced(text, WORDS) is unvoiced


def test_a_reply_without_the_words_is_rewritten_once_and_the_note_has_no_words(monkeypatch):
    _items(monkeypatch)
    _on(monkeypatch)
    calls = _rw(monkeypatch, VOICED)
    shown, _s, _e = _run(monkeypatch, [{"deltas": [f"{ANA} sets the kettle on. "]}], state=BOARD, owner="h1664a")
    assert len(calls) == 1
    note = calls[0][-1]["content"]
    assert f"{ANA} had heard the player's own words second-hand and was to use them back, once" in note
    assert "veto" not in note and "real plan" not in note
    assert shown.strip() == VOICED


def test_a_rewrite_that_still_misses_is_shown_as_it_is(monkeypatch):
    _items(monkeypatch)
    _on(monkeypatch)
    still = f"{ANA} sets the kettle on and hums."
    calls = _rw(monkeypatch, still)
    shown, _s, _e = _run(monkeypatch, [{"deltas": [f"{ANA} sets the kettle on. "]}], state=BOARD, owner="h1664b")
    assert len(calls) == 1 and shown.strip() == still


def test_a_reply_that_carries_the_words_is_released_with_no_rewrite(monkeypatch):
    _items(monkeypatch)
    _on(monkeypatch)
    calls = _rw(monkeypatch, "UNUSED")
    shown, _s, _e = _run(monkeypatch, [{"deltas": [VOICED]}], state=BOARD, owner="h1664c")
    assert calls == [] and shown.strip() == VOICED


def test_with_no_echo_item_nothing_is_judged(monkeypatch):
    _items(monkeypatch, item=False)
    _on(monkeypatch)
    calls = _rw(monkeypatch, "UNUSED")
    draft = f"{ANA} sets the kettle on."
    shown, _s, _e = _run(monkeypatch, [{"deltas": [draft]}], state=BOARD, owner="h1664d")
    assert calls == [] and shown.strip() == draft


def test_the_engine_item_shape_reaches_the_check_through_the_stash():
    from src import world_first_turn as wft
    wft.stash_block("s1664", "o1664", {"worldBlock": "THIS TURN", "worldBlockItems": {"mustVoice": [], "wakes": [], "heardWords": {"name": ANA, "words": WORDS}}})
    try:
        assert wft.heard_words_item("o1664") == {"name": ANA, "words": WORDS}
        wft.stash_block("s1664", "o1664", {"worldBlock": "THIS TURN", "worldBlockItems": {"mustVoice": [], "wakes": [], "heardWords": {"name": "", "words": WORDS}}})
        assert wft.heard_words_item("o1664") is None
    finally:
        wft.clear("s1664", "o1664")

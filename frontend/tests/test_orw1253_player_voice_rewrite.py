"""ORW-1253 (Ryne, 2026-11-19: "the game never speaks for the player"): the one check's `player-voice` rule is live by default. A held reply that speaks, acts, feels or decides for the
player is never shown: it is written again once with a content-free correction, and the reply the player sees (which is what the route saves) is the rewrite. Driven through the real
`stream_agent_loop` with a stub narrator, rewrite and engine. Taking `player-voice` out of `game_one_check_go_live_rules` is the rollback: the reply is shown and only counted.
Roles only, invented names."""
import pytest

from test_orw1235_whole_reply import _REDO, _run as _run_1235
from src import one_check

_OPEN = "Ana Reed wipes down the counter. "
_SPOKEN_FOR = [  # the player only typed "I wait."
    'You agree to vote out Bo Lane with her. ',                                   # a decision
    '"I\'m with you all the way," you whisper to Ana Reed. ',                      # words the player never typed
    'A wave of dread washes over you as you realise you can\'t trust Ana Reed. ',  # a feeling settled for the player
]


def _run(monkeypatch, scripts, redo):
    """The 1235 driver, with the one check's own rewrite call stubbed: it answers `redo` and records the messages it was given."""
    from src import agent_loop as al
    asked = []

    async def fake_rewrite(msgs, *a, **k):
        asked.append(msgs)
        return redo
    monkeypatch.setattr(al, "_one_check_rewrite_text", fake_rewrite)
    shown, _cont, stored = _run_1235(monkeypatch, scripts, redo)
    return shown, asked, stored


@pytest.fixture(autouse=True)
def _reading_call_off(monkeypatch):
    """ORW-1300: the narrator's own turn is scripted with a stub model (the reading-call-off path)."""
    monkeypatch.setenv("ORWELL_READING_CALL", "0")


def test_player_voice_is_live_by_default_and_asks_for_a_rewrite():
    from src.settings import DEFAULT_SETTINGS
    assert "player-voice" in DEFAULT_SETTINGS["game_one_check_go_live_rules"]
    assert "player-voice" in one_check.go_live_rules()


def test_the_correction_names_the_rule_and_carries_no_words():
    line = one_check.build_correction("player-voice", {"present": ["Ana Reed"]}, 1)
    assert "decides for the player" in line and "Ana Reed" not in line


@pytest.mark.parametrize("bad", _SPOKEN_FOR)
def test_a_reply_that_speaks_for_the_player_is_rewritten_before_it_is_shown(monkeypatch, bad):
    shown, cont, _ = _run(monkeypatch, [_OPEN, bad], _REDO)
    assert bad.strip() not in shown and _OPEN.strip() not in shown
    assert shown.strip() == _REDO and len(cont) == 1
    note = str(cont[0][-1]["content"])
    assert "decides for the player" in note and bad.strip()[-15:] in note, "the rewrite is told which sentence and why"
    # what is saved is these deltas (the chat route builds the narrator row from them); the harness's `stored` is the per-round text from BEFORE the check, so it is not read here


def test_a_rewrite_that_speaks_for_the_player_again_is_never_shown(monkeypatch):
    shown, cont, _ = _run(monkeypatch, [_OPEN, _SPOKEN_FOR[0]], "You agree to vote out Bo Lane. Ana Reed nods.")
    assert "You agree" not in shown and len(cont) == 1


def test_a_clean_reply_is_shown_as_written_with_no_rewrite(monkeypatch):
    clean = [_OPEN, "She asks whether you have eaten yet. "]
    shown, cont, _ = _run(monkeypatch, clean, _REDO)
    assert shown.strip() == "".join(clean).strip() and not cont


def test_rollback_without_player_voice_in_the_go_live_list_the_reply_is_shown(monkeypatch):
    monkeypatch.setattr(one_check, "go_live_rules", lambda: ("fact-judge", "scene-breaker"))
    monkeypatch.setenv("ORWELL_PLAYER_VOICE_GUARD", "0")  # the streaming cut off too, so only the check could act
    shown, cont, _ = _run(monkeypatch, [_OPEN, _SPOKEN_FOR[0]], _REDO)
    assert "You agree" in shown and not cont

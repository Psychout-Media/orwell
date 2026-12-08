"""A houseguest the player speaks to as they leave the room keeps their answer (12-08 replay: the line was cut and the turn with it). Roles only."""
import asyncio

from routes import chat_helpers as ch
from src import orwell_show_brief as brief

U = "u-way-out"
STAYED, LEAVER = "Alpha Role", "Bravo Role"
ROSTER = [{"id": f"npc:{i}", "name": n, "status": "active"} for i, n in enumerate((STAYED, LEAVER), 1)]
ANSWER = f'{LEAVER} turns back.\n\n@[{LEAVER}] — "Which list do you mean?"\n'


def _wall(monkeypatch, said, text=ANSWER, left=(LEAVER,)):
    monkeypatch.setattr(brief, "handed_over", lambda user: {"left": list(left), "arrived": []})
    monkeypatch.setitem(ch._TURN_PLAYER_MSG, U, said)
    state = {"whereabouts": {"room": "kitchen", "present": [{"name": STAYED}], "nearby": []}, "house": ROSTER}
    return asyncio.run(ch.screen_presence_wall(U, text, state=state))


def test_the_one_you_asked_answers_on_the_way_out(monkeypatch):
    assert _wall(monkeypatch, "Bravo, what list is that?") == ANSWER


def test_a_leaver_you_did_not_speak_to_is_still_cut(monkeypatch):
    assert "Which list" not in _wall(monkeypatch, "Alpha, what list is that?")


def test_someone_not_leaving_this_turn_is_cut_even_when_named(monkeypatch):
    assert "Which list" not in _wall(monkeypatch, "Where did Bravo go?", left=())

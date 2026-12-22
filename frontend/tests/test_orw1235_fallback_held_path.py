"""ORW-1235 (#4827): the plain line a withheld whole reply falls back to names who is in the room ONLY from an absent-person conflict. Driven through agent_loop's real held-reply
path (the hold on, the real check, the real fallback): the stub model's draft has a sleeper speak, the redo comes back empty, and the player is shown the neutral line, never the sleeper
named as "the only one here". Stubbed model, invented names."""
import pytest

pytestmark = pytest.mark.usefixtures("presence_wall_count_only")  # as test_orw1235_whole_reply.py: the streaming screen's own behaviour

from test_a2_presence_wall import _house, _state
from test_orw408_sentence_rewrite import BAD, CLEAN_A, TAIL, _drive
from test_orw1235_whole_reply import _shown

NEUTRAL = "The room is quiet for a moment."


@pytest.fixture(autouse=True)
def _reading_call_off(monkeypatch):
    """The narrator's own turn scripted with a stub model is the reading-call-off path (as test_orw1235_whole_reply.py)."""
    monkeypatch.setenv("ORWELL_READING_CALL", "0")


def _run(monkeypatch, state, deltas, redo):
    from src import orwell_engine as oe

    async def board(user=None, timeout=None):
        return dict(state)
    monkeypatch.setattr(oe, "get_game_state", board)
    extra = {}
    _, cont, stored, _ = _drive(monkeypatch, rounds_scripts=[{"deltas": deltas}], redo=redo, state=state, extra=extra)
    return _shown(extra["chunks"]), cont, stored


def test_a_sleeper_who_speaks_and_an_empty_redo_give_the_neutral_line_never_the_sleeper_as_the_room(monkeypatch):
    # The sleeper is IN the room (so the presence wall has nothing to say): the only conflict is the asleep one, whose detail is the sleeper's name, not the room's list.
    state = {**_state("living-room", present=["Ana Reed", "Sleeper Role"], house=_house(active=["Ana Reed", "Sleeper Role"])), "asleep": [{"name": "Sleeper Role"}]}
    shown, cont, stored = _run(monkeypatch, state, [CLEAN_A, BAD, TAIL], "")
    assert len(cont) == 1, "the draft was held and written again once"
    assert shown.strip() == NEUTRAL, f"the plain line is the neutral one, got {shown!r}"
    assert "only one here" not in shown and stored[0] == shown.strip()


def test_a_sleeper_who_speaks_and_a_second_failure_also_give_the_neutral_line(monkeypatch):
    # The redo has the sleeper speak again: the second failure falls back the same way.
    state = {**_state("living-room", present=["Ana Reed", "Sleeper Role"], house=_house(active=["Ana Reed", "Sleeper Role"])), "asleep": [{"name": "Sleeper Role"}]}
    shown, _, _ = _run(monkeypatch, state, [CLEAN_A, BAD, TAIL], BAD)
    assert shown.strip() == NEUTRAL, f"got {shown!r}"

"""The message that finishes a house event: the engine has already let the house scatter, and the reply still tells the finish with everyone there. Those lines stay (12-08 practice week:
a competition's last turn lost whole speaker turns). Roles only."""
import asyncio

from routes import chat_helpers as ch

U = "u-event-finish"
STAYED, LEFT, NEVER = "Role Alpha", "Role Bravo", "Role Charlie"
ROSTER = [{"id": f"npc:{i}", "name": n, "status": "active"} for i, n in enumerate((STAYED, LEFT, NEVER), 1)]
REPLY = f'@[{LEFT}] — "I had it. I had it."\n\n{LEFT} steps off the platform.\n'


def _where(room, present, **kw):
    return {"room": room, "present": [{"name": n} for n in present], "nearby": [], **kw}


def _wall(text, w0):
    ch.freeze_capture_whereabouts(U, w0)
    # the board as the reply is checked: the event is over and one houseguest has walked off
    state = {"whereabouts": _where("backyard", [STAYED]), "house": ROSTER}
    try:
        return asyncio.run(ch.screen_presence_wall(U, text, state=state))
    finally:
        ch.freeze_capture_whereabouts(U, None)


def test_the_finish_keeps_the_lines_of_whoever_was_at_the_event():
    gathered = _where("backyard", [STAYED, LEFT], houseEvent={"kind": "hoh-competition"})
    assert _wall(REPLY, gathered) == REPLY


def test_without_a_house_event_at_send_time_the_absent_speaker_is_still_cut():
    assert LEFT not in _wall(REPLY, _where("backyard", [STAYED, LEFT]))


def test_someone_who_was_not_at_the_event_either_is_still_cut():
    gathered = _where("backyard", [STAYED, LEFT], houseEvent={"kind": "hoh-competition"})
    assert NEVER not in _wall(f'@[{NEVER}] — "Over here."\n', gathered)

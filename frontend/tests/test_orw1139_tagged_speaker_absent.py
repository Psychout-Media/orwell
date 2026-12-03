"""ORW-1139: a houseguest who is not in the room cannot speak there through a speaker-tagged line with an action between the tag and the words ("@[Name] — *sits* \\"Night.\\""),
including after the same reply walks them out. Roles only."""
import asyncio

import pytest

from routes.chat_helpers import screen_presence_wall

HERE, GONE, NEXT_DOOR = "Here Role", "Gone Role", "Near Role"
STATE = {"started": True,
         "whereabouts": {"room": "bedroom-a", "present": [{"id": "npc:1", "name": HERE}], "nearby": [{"room": "landing", "present": [{"id": "npc:4", "name": NEXT_DOOR}]}]},
         "house": [{"id": f"npc:{i}", "name": n, "status": "active"} for i, n in ((1, HERE), (3, GONE), (4, NEXT_DOOR))]}


def _wall(text):
    return asyncio.run(screen_presence_wall("u", text, state=STATE))


@pytest.mark.parametrize("who", [GONE, "Gone", NEXT_DOOR])
@pytest.mark.parametrize("line", ['@[{who}] — *sits on the dresser* "Night."', '@[{who}] — leaning on the frame, "Night."', '**@[{who}]** *grins* "Night."'])
def test_an_absent_houseguests_tagged_line_is_dropped(who, line):
    assert "Night" not in _wall(line.format(who=who))


def test_leaving_and_then_speaking_in_the_same_reply_is_dropped():
    out = _wall(f'{GONE} slips out into the hall.\n\n@[{GONE}] — *sits back down* "Night."')
    assert "slips out" in out and "Night" not in out


def test_a_present_houseguests_tagged_line_stays():
    line = f'@[{HERE}] — *sits on the dresser* "Night."'
    assert _wall(line) == line


def test_a_tagged_line_framed_from_the_next_room_stays():
    line = f'@[{NEXT_DOOR}] — *calls from the other room* "Night."'
    assert _wall(line) == line

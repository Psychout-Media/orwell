"""ORW-752 - at the casting door, a player who has played before is offered new-or-return; a first-timer is not."""
from routes.chat_helpers import casting_return_note


def test_the_note_names_the_players_own_people_and_the_two_levers():
    note = casting_return_note({"started": False, "ownCharacters": [{"season": 1, "name": "Role Alpha"}]})
    assert "Role Alpha (season 1)" in note and "returnAs" in note and 'start "return"' in note


def test_a_first_timer_gets_no_note():
    assert casting_return_note({"started": False}) == ""
    assert casting_return_note(None) == ""

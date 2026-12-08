"""ORW-935: words the player speaks in quotes are not a house search; a quoted question that names a houseguest still is."""
from routes import chat_helpers

STATE = {"house": [{"id": "npc:1", "name": "Kai Moreno", "status": "active"}, {"id": "npc:2", "name": "Ana Reed", "status": "active"}]}


def test_quoted_speech_naming_nobody_is_not_a_search():
    for msg in (
        'I lean in and say, "Where\'s yours?"',
        'I grin. "Where is yours, then?" I ask.',
        'I smile “Where\'s yours?” and shrug.',
    ):
        assert not chat_helpers._is_house_search(msg, STATE), msg


def test_quoted_where_is_a_houseguest_is_still_a_search():
    assert chat_helpers._is_house_search('I ask Ana, "Where is Kai?"', STATE)
    assert chat_helpers._is_house_search('I ask Ana, "where\'s kai?"', STATE)


def test_unquoted_search_and_unclosed_quote_unchanged():
    assert chat_helpers._is_house_search("Where is Kai?", STATE)
    assert chat_helpers._is_house_search('Where is Kai? I say "hold on', STATE)
    assert chat_helpers._is_house_search("search the whole house", STATE)
    assert chat_helpers._is_house_search('I ask "Where\'s yours?" then check every room', STATE)


def test_no_state_drops_every_quote():
    assert not chat_helpers._is_house_search('I say "Where\'s yours?"')
    assert chat_helpers._is_house_search("Where is everybody?")

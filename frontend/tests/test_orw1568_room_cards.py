"""ORW-1568 (0206 left for later, Ryne 2026-12-08: "I like 1 and 2"): the season's house writer writes each room's own card with its name and look (one call, the same write-back); the engine reads it."""
from src import orwell_house_authoring as H


def test_the_house_writer_asks_for_a_written_card_for_every_room():
    text = H.build_messages({"demographicSkew": "x", "regionalFlavor": "y"}, 5)[0]["content"]
    assert "CARD" in text and '"card"' in text
    assert "60-600 characters" in text  # the engine's bounds (ROOM_CARD_CHARS)
    assert "no digits" in text  # the engine drops a card with a digit
    for r in H.ROOM_IDS:
        assert r in text


def test_a_card_rides_the_parsed_house_to_the_write_back():
    raw = '{"name":"N","pitch":"P","rooms":{"kitchen":{"name":"the kitchen","look":"L","card":"Stepping in, the room hums."}}}'
    house = H.parse_house(raw)
    assert house["rooms"]["kitchen"]["card"] == "Stepping in, the room hums."

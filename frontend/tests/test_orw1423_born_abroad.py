"""ORW-1423: the engine's born-abroad facet reaches the biography writer as fact and the player's dossier as a "Born" row."""
import json

from src import orwell_cast_authoring as ca
from routes import orwell_routes as r

ABROAD = {"place": "Philippines", "arrivedAge": 14}
ISLAND = {"place": "Puerto Rico", "arrivedAge": 19, "island": True}


def test_line_reads_the_facet_and_is_empty_without_it():
    assert ca.born_abroad_line(ABROAD) == "born in Philippines, came to the US at 14"
    assert ca.born_abroad_line(ISLAND) == "born in Puerto Rico, moved to the mainland at 19"
    for bad in (None, {}, {"place": "Philippines"}, {"place": 3, "arrivedAge": 4}, "Philippines"):
        assert ca.born_abroad_line(bad) == ""


def test_the_biography_writer_is_told_where_they_were_born():
    npc = {"id": "npc:1", "name": "A B", "age": 33, "vocation": "pharmacist", "hometown": "Daly City, CA", "bornAbroad": ABROAD}
    text = json.dumps(ca.build_authoring_messages(npc), ensure_ascii=False)
    assert "born in Philippines, came to the US at 14" in text
    del npc["bornAbroad"]
    assert "came to the US" not in json.dumps(ca.build_authoring_messages(npc), ensure_ascii=False)


def test_the_dossier_shows_a_born_row_only_for_someone_born_abroad():
    assert r._public_persona({"hometown": "Daly City, CA", "bornAbroad": ABROAD})["bornAbroad"] == "Philippines, came to the US at 14"
    assert r._public_persona({"hometown": "Orlando, FL", "bornAbroad": ISLAND})["bornAbroad"] == "Puerto Rico, moved to the mainland at 19"
    assert "bornAbroad" not in r._public_persona({"hometown": "Daly City, CA"})

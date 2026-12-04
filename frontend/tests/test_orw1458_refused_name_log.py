"""ORW-1458 / ORW-1470 (audit AU10): a writer name the name check refuses is not forwarded. That is not a substitute: every rostered houseguest
already carries its committed name and the writer is told to keep it. The log says so instead of "the corpus name stands"."""
import json

from src import orwell_cast_authoring as ca


def test_a_refused_name_is_not_forwarded_and_the_log_says_the_committed_name_stands():
    lines = []
    lid = ca.logger.add(lambda m: lines.append(str(m)), level="INFO")
    try:
        out = ca.parse_authored_profile(json.dumps({"name": "Brrtthh Smith"}), "npc:2")
    finally:
        ca.logger.remove(lid)
    assert out is None or "name" not in out
    hit = [ln for ln in lines if "npc:2" in ln]
    assert hit and "the committed name stands" in hit[0] and "corpus name stands" not in hit[0]


def test_a_real_name_is_forwarded():
    out = ca.parse_authored_profile(json.dumps({"name": "Greg Schmitt", "vocation": "plumber"}), "npc:2")
    assert out and out["name"] == "Greg Schmitt"

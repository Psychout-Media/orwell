"""ORW-1552: the reading calls a daytime lie-down `bed`; the game runs it as a nap before the narrator, once, and never narrates one it did not run."""
import json

import pytest

from src import act_first as af
from tests.test_orw417_nap import DEEPSEEK, _LAST_CHUNKS, _NAP_OK, _NAP_REFUSED, _drive


@pytest.mark.parametrize("result,belt", [(_NAP_OK, "act-first:nap"), (_NAP_REFUSED, "act-first-blocked:nap")])
def test_a_stashed_nap_runs_once_through_the_loop(monkeypatch, result, belt):
    af.put_stash("orw1552", {"outcome": "reading", "text": "I curl up for a while.", "done": [], "pending": [("nap", {"hours": 2.0})], "blocked": [], "notes": []})
    seen = []
    rounds, belts, _, executed = _drive(monkeypatch, text="I curl up for a while.", model=DEEPSEEK, owner="orw1552", nap_result=result, capture_blocks=seen)
    assert executed == ["nap"] and json.loads(seen[0].content) == {"hours": 2.0}
    assert belts.get(belt) == 1
    assert rounds[0]["n_system"] > 1  # the narrator is told what the game did

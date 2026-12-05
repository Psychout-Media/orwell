"""ORW-1296 (TC-3.8): an act the game has no rule for is remembered in the player's own words with who was there; once per message; never dropped. Roles only."""
import asyncio
import importlib

import pytest

importlib.import_module("src.agent_tools")
rd = importlib.import_module("src.reading_dispose")
af = importlib.import_module("src.act_first")
from test_orw1290_reading_dispose import Eng, P, ROSTER, read  # noqa: E402


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    monkeypatch.setenv("ORWELL_READING_CALL", "1")
    af.take_stash("u")
    rd.other_recorded("u")


class RecEng(Eng):
    def __init__(self, ans=None):
        super().__init__()
        self.ans = {"id": "e1"} if ans is None else ans

    async def record_interaction(self, content, with_ids=None, initiator="player", user=None, **k):
        self.calls.append(("record", content, tuple(with_ids or ())))
        return self.ans


def go(reading, eng):
    return asyncio.run(rd.dispose_before_narrator("odd act", "u", "m1", engine=eng, reading=reading))


def other(ids=("hg2",), words="I hide Bravo's sunglasses in the freezer"):
    return P("other", ids, None, words)


def test_other_from_table():
    f = lambda *p: rd.other_from(list(p), roster=ROSTER)
    assert f(other()) == {"ids": ["hg2"], "words": "I hide Bravo's sunglasses in the freezer"}
    assert f(other(ids=())) is None, "no one named: the old paths"
    assert f(other(words="")) is None
    assert f(other(), other()) is None, "two unmatched acts: the old paths"
    assert f(other(), P("move", (), "kitchen")) is None
    assert f(other(), P("talk", ("hg1",))) is not None, "speech beside it does not stop the record"


def test_the_act_is_recorded_in_the_players_words_with_the_target_once():
    eng = RecEng()
    assert go(read(other()), eng) is True
    assert eng.calls.count(("record", "I hide Bravo's sunglasses in the freezer", ("hg2",))) == 1
    st = af.take_stash("u")
    assert st["done"] and "in their own words" in st["notes"][0]
    assert rd.other_recorded("u") is True and rd.other_recorded("u") is False, "one-shot: the scene belt stands down once"


def test_an_engine_error_or_no_target_leaves_the_old_paths():
    assert go(read(other()), RecEng({"error": "x"})) is False
    eng = RecEng()
    assert go(read(other(ids=())), eng) is False and not eng.calls


def test_the_reading_proposes_the_nature_and_the_engine_sizes_it_once_per_message():
    eng = RecEng()
    p = other(); p["nature"] = "bonding"
    assert go(read(p), eng) is True
    import inspect  # the fake keeps no kwargs; the nature rides as `kind`, no number anywhere
    assert rd.other_from([p], roster=ROSTER)["nature"] == "bonding"
    assert "nature" not in (rd.other_from([other()], roster=ROSTER) or {}), "no nature proposed: the record alone, as before"
    rc = importlib.import_module("src.reading_call")
    ok = rc.validate([{"name": rc.TOOL_NAME, "arguments": {"proposals": [{"kind": "other", "targets": {"ids": ["hg2"]}, "words": "w", "nature": "bonding"}]}}], roster=ROSTER, rooms=[])
    bad = rc.validate([{"name": rc.TOOL_NAME, "arguments": {"proposals": [{"kind": "other", "targets": {"ids": ["hg2"]}, "words": "w", "nature": "adores"}]}}], roster=ROSTER, rooms=[])
    assert ok[0]["nature"] == "bonding" and "nature" not in bad[0], "only the engine's own natures survive"

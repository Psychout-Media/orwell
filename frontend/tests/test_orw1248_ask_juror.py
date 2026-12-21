"""ORW-1248 slice 9: the player's question to a juror is put to the engine by the reading. Roles only."""
import asyncio
from src import reading_accusations as ra

class Eng:
    def __init__(self, res): self.res, self.calls = res, []
    async def ask_juror(self, jid, idempotency_key=None, user=None): self.calls.append(jid); return self.res

R = {"a": "A", "b": "B"}
def run(res, ids):
    e = Eng(res)
    return e, asyncio.run(ra._juror(ids, engine=e, user=None, roster=R, idem=None))

def test_told_voices_only_the_content():
    e, got = run({"told": True, "content": "X"}, ["a"])
    assert got[0] == "askJuror" and '"X"' in got[2] and e.calls == ["a"]

def test_not_told_and_refused_notes():
    assert "does NOT tell" in run({"told": False}, ["a"])[1][2]
    assert "done talking for the day" in run({"told": False, "refused": "wrapped-up-for-the-day", "reason": "r"}, ["a"])[1][2]

def test_nobody_or_several_or_no_answer_commits_nothing():
    assert run({"told": True}, [])[1] is None and run({"told": True}, ["a", "b"])[1] is None
    assert run({"error": "x"}, ["a"])[1] is None

def test_orw1782_backing_is_voiced_even_when_nothing_else_is_told():
    # The engine recorded the juror's claim in this talk: the note hands exactly that over, never "does NOT tell".
    note = run({"told": False, "backing": "A says they're backing B to win."}, ["a"])[1][2]
    assert "A says they're backing B to win." in note and "does NOT tell" not in note and "their own claim" in note
    both = run({"told": True, "content": "X", "backing": "A says they're backing B to win."}, ["a"])[1][2]
    assert "backing B" in both and '"X"' in both

def test_orw1782_tool_description_names_backing():
    # A direct askJuror call hands back `backing`: the description tells the narrator to voice it, never to deflect over it.
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "src" / "tool_schemas.py").read_text(encoding="utf-8")
    assert "Returns {told, bearing, content, backing?}" in src and "if told is false and there is no backing, play the deflection" in src

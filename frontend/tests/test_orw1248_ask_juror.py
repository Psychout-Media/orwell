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

"""ORW-1248 slice 8: a clear out-of-character wish to leave raises the confirmation card from the reading; nothing else changes. Roles only."""
import asyncio
from src import reading_accusations as ra

class Eng:
    def __init__(self, res): self.res, self.calls = res, 0
    async def request_self_eviction(self, user=None): self.calls += 1; return self.res
    async def get_visible_state(self, user=None): return {}

def test_leave_raises_card_and_notes_the_confirm_rule():
    e = Eng({"pending": {"kind": "spectator-choice"}})
    got = asyncio.run(ra._leave(engine=e, user=None))
    assert e.calls == 1 and got[0] == "requestSelfEviction" and "do not treat their line as the confirmation" in got[2]

def test_leave_refused_commits_nothing():
    assert asyncio.run(ra._leave(engine=Eng({"error": "x"}), user=None)) is None

def test_leave_is_a_reading_kind_and_survives_an_aside():
    from src import reading_call
    assert "leave" in reading_call.KINDS and "leave" in ra.KINDS

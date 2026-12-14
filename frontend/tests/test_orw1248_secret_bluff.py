"""ORW-1248 slice 7: a flagged bluff is put to the engine (never the narrator) only when no learned fact fits. Roles only."""
import asyncio
from src import reading_secrets as rs

class Eng:
    def __init__(self): self.calls = []
    async def get_visible_state(self, user=None): return {"knowledge": []}
    async def expose_secret(self, **kw): self.calls.append(("expose", kw)); return {"exposed": True}
    async def trade_secret(self, npc, **kw): self.calls.append(("trade", npc, kw)); return {"accepted": False, "refused": "declined"}

async def _none(_c, _w): return None

def _run(kind, bluff, ids, about=None):
    e = Eng()
    p = {"kind": kind, **({"bluff": True} if bluff else {}), **({"secretAbout": about} if about else {})}
    r = asyncio.run(rs.act(p, ids, here={"a", "b", "c"}, engine=e, user=None, roster={"a": "A", "b": "B", "c": "C"}, pick=_none, idem=None))
    return e, r

def test_expose_bluff_goes_to_engine_when_flagged():
    e, r = _run("expose", True, ["a"])
    assert r and r[0] == "exposeSecret" and e.calls[0][1]["bluff"] is True and e.calls[0][1]["subject"] == "a"

def test_expose_unflagged_with_nothing_learned_commits_nothing():
    e, r = _run("expose", False, ["a"])
    assert r is None and not e.calls

def test_trade_bluff_needs_a_named_third_party():
    e, r = _run("trade", True, ["a"], about="b")
    assert r and e.calls[0][2]["bluff"] is True and e.calls[0][2]["subject"] == "b"
    e, r = _run("trade", True, ["a"])
    assert r is None and not e.calls

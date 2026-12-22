"""ORW-1235: the plain line a withheld whole reply falls back to names who is in the room only from an absent-person conflict. Another conflict's detail (a sleeper's name, a room, a veto label) must never be read as the room's list. Invented ids only."""
import inspect

from src import agent_loop as al
from src import predisplay_check as pd


def test_the_fallback_detail_is_taken_from_absent_conflicts_only():
    src = inspect.getsource(al)
    assert "c.fact == _pd_fa and c.detail" in src


def test_a_non_absent_detail_would_have_read_as_the_room_list():
    # the failure this prevents: the fallback treats whatever detail it is given as names present
    assert pd.whole_reply_fallback("Role A") == "Role A is the only one here with you right now."
    # so the caller must hand it "" for a conflict that is not about who is present
    assert pd.whole_reply_fallback("") == "The room is quiet for a moment."
    conflicts = [pd.Conflict(pd.FACT_ASLEEP, "Role A"), pd.Conflict(pd.FACT_EVENT_ROOM, "Kitchen")]
    detail = next((c.detail for c in conflicts if c.fact == pd.FACT_ABSENT and c.detail), "")
    assert pd.whole_reply_fallback(detail) == "The room is quiet for a moment."
    mixed = conflicts + [pd.Conflict(pd.FACT_ABSENT, "Role B, Role C")]
    detail = next((c.detail for c in mixed if c.fact == pd.FACT_ABSENT and c.detail), "")
    assert pd.whole_reply_fallback(detail) == "Role B and Role C are the only ones here with you right now."

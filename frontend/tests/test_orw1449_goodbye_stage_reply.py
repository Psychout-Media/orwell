"""ORW-1449 second half: a turn at the goodbye stage always yields a visible reply. The reply that reveals an eviction is held and checked like any game turn; when the narrator gives nothing
(or every draft is discarded) while the player's `goodbye-message` card is open, the held reply still delivers the plain line from the engine's facts, never an empty bubble. Only a narrator
outage (`narrator_paused`) airs nothing, and that is the route's own aired-nothing path. Stubbed engine read; roles only."""
import asyncio

from test_orw1235_whole_reply import _BOARD, _PLAIN, _route_text

from src import agent_loop as al
from src import predisplay_check as pc

GOODBYE = {**_BOARD, "pending": {"kind": "goodbye-message", "evictee": "player"}}


def _feed(h, events):
    async def go():
        out = []
        for e in events:
            out += await h.feed(e)
        return out
    return asyncio.get_event_loop().run_until_complete(go())


def test_an_empty_narration_at_the_goodbye_stage_delivers_the_plain_line(monkeypatch):
    monkeypatch.setattr(pc, "_fresh_state", lambda owner: (dict(GOODBYE), False))
    out = _feed(al._HeldReply("u1449"), ['data: {"type": "metrics", "data": {}}\n\n', "data: [DONE]\n\n"])
    assert _route_text(out).strip() == _PLAIN


def test_every_draft_discarded_at_the_goodbye_stage_still_delivers_the_plain_line(monkeypatch):
    monkeypatch.setattr(pc, "_fresh_state", lambda owner: (dict(GOODBYE), False))
    out = _feed(al._HeldReply("u1449"), ['data: {"delta": "A line the checks throw out."}\n\n', 'data: {"type": "_held", "discard": "A line the checks throw out."}\n\n', "data: [DONE]\n\n"])
    assert _route_text(out).strip() == _PLAIN


def test_a_narrator_outage_airs_nothing_here_the_route_owns_that(monkeypatch):
    monkeypatch.setattr(pc, "_fresh_state", lambda owner: (dict(GOODBYE), False))
    out = _feed(al._HeldReply("u1449"), ['data: {"type": "narrator_paused"}\n\n', "data: [DONE]\n\n"])
    assert _route_text(out).strip() == ""

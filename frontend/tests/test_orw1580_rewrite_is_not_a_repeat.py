"""ORW-1580 (dev practice week 2026-12-08): during the Head of Household competition one wrong fact sent the reply to be rewritten; the rewrite kept the other sentences, all 23 were cut as "repeats" of
the draft the player never saw, and the player got a bare list of who was in the room. Real path: the draft, then the rewrite, through the same guarded-chunk helper the stream uses."""
import asyncio

from src import agent_loop as al
from src import orwell_comp_repeat as cr

DRAFT = ("The platforms stand in a row across the rink with the snow flat and hard around them. "
         "A groan comes up from the sidelines and rolls the whole length of the ice. "
         "Somebody near the end of the row shifts their weight and looks straight down.")


def run(text, owner):
    got, _ = asyncio.run(al._guard_stream_chunk(text, owner, ooc_open="", scene_broken=False, emitted_visible=False, cutaway_emitted=False, flush=True))
    return got.text


def test_the_rewrite_of_an_unshown_draft_keeps_its_sentences():
    owner = "orw1580"
    cr.reset(owner)
    cr._led(owner).live = True
    assert "platforms" in run(DRAFT, owner)  # the draft goes through the stream helpers first
    token = al._OC_REWRITE_PASS.set(True)
    try:
        shown = run(DRAFT, owner)
    finally:
        al._OC_REWRITE_PASS.reset(token)
    cr.reset(owner)
    for piece in ("platforms stand", "groan comes up", "shifts their weight"):
        assert piece in shown


def test_a_repeat_inside_one_reply_is_still_cut():
    owner = "orw1580b"
    cr.reset(owner)
    cr._led(owner).live = True
    run(DRAFT, owner)
    again = run(DRAFT, owner)
    cr.reset(owner)
    assert "platforms stand" not in again

"""ORW-1629: a turn that died partway (a Stop, a timeout, a disconnect) must not leave the "this turn's message was read" mark set for the player's NEXT turn: that turn would run its
prose request without the reading's tools and its changes would be silently ignored. The mark is cleared at the start of every player turn, before the reading runs. Roles only."""
import importlib
import re
from pathlib import Path

rt = importlib.import_module("src.reading_turn")


def test_a_turn_stopped_after_the_reading_leaves_no_mark_for_the_next_turn():
    rt.start_turn("owner")
    rt._mark("owner", {"outcome": "read"})          # the reading ran for the first turn ...
    assert rt.turn_was_read("owner") is True
    # ... and the turn died here (a Stop: nothing clears the mark on that path). The next player turn opens:
    rt.start_turn("owner")
    assert rt.turn_was_read("owner") is False and rt.turn_reading_failed("owner") is False


def test_a_failed_reading_mark_is_cleared_the_same_way():
    rt._mark("owner", {"outcome": "fallback-timeout"})
    assert rt.turn_reading_failed("owner") is True
    rt.start_turn("owner")
    assert rt.turn_reading_failed("owner") is False


def test_every_player_turn_starts_by_clearing_it_before_the_reading_runs():
    src = (Path(__file__).resolve().parent.parent / "routes" / "chat_helpers.py").read_text()
    start = src.index("_reading_start_turn(user)")
    first_reading = min(i for i in (src.find("reading_decides_acts(user)", start - 4000), src.find("dispose_before_narrator(", start - 4000)) if i != -1)
    assert start < first_reading, "start_turn must come before the reading's first use in the turn"
    assert len(re.findall(r"_reading_start_turn\(user\)", src)) == 1


def test_a_turn_that_ends_through_the_exception_path_leaves_no_mark():
    import asyncio
    from src import orwell_stream_failure as sf

    async def dies():
        rt._mark("owner-x", {"outcome": "read"})
        yield "data: first\n\n"
        raise RuntimeError("the turn died partway")

    async def run():
        out = []
        async for chunk in sf.guard_stream(dies, session="s", user="owner-x", live_game=True):
            out.append(chunk)
        return out

    assert asyncio.run(run())
    assert rt.turn_was_read("owner-x") is False and rt.turn_reading_failed("owner-x") is False


def test_a_stopped_turn_leaves_no_mark_either():
    import asyncio
    from src import orwell_stream_failure as sf

    async def slow():
        rt._mark("owner-y", {"outcome": "read"})
        yield "data: first\n\n"
        await asyncio.sleep(30)
        yield "data: never\n\n"

    async def run():
        g = sf.guard_stream(slow, session="s", user="owner-y", live_game=True)
        await g.__anext__()
        await g.aclose()   # the Stop: the consumer goes away mid-stream

    asyncio.run(run())
    assert rt.turn_was_read("owner-y") is False


def test_a_late_end_of_turn_one_does_not_clear_turn_twos_mark():
    """Turn 1 starts; turn 2 (a send during the stream, a mid-generation join) starts and is read; turn 1's finally then runs: turn 2's mark stands, so its prose still goes without tools."""
    t1 = rt.start_turn("owner-z")
    t2 = rt.start_turn("owner-z")
    assert t2 != t1
    rt._mark("owner-z", {"outcome": "read"})
    rt.end_turn("owner-z", t1)            # turn 1's stale finally
    assert rt.turn_was_read("owner-z") is True
    rt.end_turn("owner-z", t2)            # turn 2's own end clears it
    assert rt.turn_was_read("owner-z") is False


def test_the_stream_guard_ends_only_its_own_turn():
    import asyncio
    from src import orwell_stream_failure as sf

    async def run():
        rt.start_turn("owner-w")
        g = sf.guard_stream(lambda: _two_chunks("owner-w"), session="s", user="owner-w", live_game=True)
        await g.__anext__()               # turn 1's stream is running ...
        rt.start_turn("owner-w")          # ... turn 2 opens and is read ...
        rt._mark("owner-w", {"outcome": "read"})
        async for _ in g:                 # ... then turn 1's stream ends
            pass

    async def _two_chunks(owner):
        yield "data: a\n\n"
        yield "data: [DONE]\n\n"

    asyncio.run(run())
    assert rt.turn_was_read("owner-w") is True

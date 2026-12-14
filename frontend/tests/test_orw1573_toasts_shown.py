"""ORW-1573 - one reply voices toasts of houseguests the engine has not released: after the reply is shown, one model reading says who gave their own toast and it is written back (``recordToastsShown``),
so the engine never releases them again. Through the REAL game-turn loop with a stub narrator and a stub reading; invented names only."""
import asyncio

import pytest

from test_a2_presence_wall import _house, _state
from test_one_check_wired import _clean, _run  # noqa: F401  (the registry reset fixture rides along)

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off")]

ANA, BO, CY = "Ana Reed", "Bo Lane", "Cy Moss"
ENTRANCE = {"stage": "toast", "index": 16, "total": 16, "arrivedNames": [ANA, BO, CY], "speakers": [{"id": "a", "name": ANA}], "toastRemaining": 3}
BOARD = dict(_state("living-room", present=[ANA, BO, CY], house=_house(active=[ANA, BO, CY])), beatSeq=3, phase="premiere", premiere={"entrance": ENTRANCE})
REPLY = ('Ana Reed raises her glass. "To good locks." Bo Lane lifts his glass to the room. "Bo, welder, and here is to a loud summer." '
         "Cy Moss clinks her glass against his and laughs.")


@pytest.fixture
def circle(monkeypatch):
    from routes import chat_helpers as ch
    from src import orwell_engine as oe
    from src import orwell_toasts_shown as ts
    ts._LAST.clear()
    ts._DRAFT.clear()
    written, asked = [], []

    async def record(names, user=None, phase="final"):  # ORW-1616: `phase` rides along; `written` keeps the FINAL tells only (a draft only holds back)
        if phase != "draft":
            written.append(list(names))
        return {"recorded": len(names)}

    async def call(url, model, messages, tools, **kw):
        asked.append(messages[-1]["content"])
        return [{"name": ts.TOOL_NAME, "arguments": {"toasts": [
            {"name": BO, "words": "Bo, welder, and here is"},
            {"name": CY, "words": "words that are nowhere in the reply"},  # an unbacked report is thrown away
        ]}}]

    monkeypatch.setattr(oe, "record_toasts_shown", record)
    monkeypatch.setattr(ts, "_endpoint", lambda owner: ("http://stub", "m", {}))
    monkeypatch.setattr("src.llm_core.llm_tool_call_async", call)
    for owner in ("o1573", "o1573u"):
        monkeypatch.setitem(ch._PREMIERE_ENTRANCE_STAGE, ch._runway_key(owner), "toast")
    return written, asked, oe, ts


def test_the_real_loop_writes_back_the_toast_the_shown_reply_ran_ahead_with(monkeypatch, circle):
    written, asked, _oe, _ts = circle
    shown, _stored, _extra = _run(monkeypatch, [{"deltas": [REPLY]}], state=BOARD, owner="o1573")
    assert "loud summer" in shown, "the reply is shown whole: nothing is cut"
    assert written == [[BO]] and len(asked) == 1, "read once, written once"
    assert ANA not in asked[0].split("Passage:")[0], "the released speaker is not asked about"


def test_nothing_is_read_once_the_circle_is_done_and_a_failed_reading_records_nothing(monkeypatch, circle):
    written, asked, oe, ts = circle

    async def board(user=None, timeout=None):
        return dict(BOARD, premiere={"entrance": dict(ENTRANCE, stage="done")})

    monkeypatch.setattr(oe, "get_game_state", board)
    assert asyncio.run(ts.after_turn(REPLY, "o1573u")) == 0 and asked == []

    async def toast(user=None, timeout=None):
        return dict(BOARD)

    async def down(*a, **k):
        raise TimeoutError("no model")

    monkeypatch.setattr(oe, "get_game_state", toast)
    assert asyncio.run(ts.after_turn(REPLY, "o1573u", call=down)) == 0 and written == []


def test_a_reading_cut_short_by_stop_does_not_block_the_stop_path_reading_the_same_reply(monkeypatch, circle):
    """ORW-1573 slice 1 (review): Stop cancels the end-of-turn reading while it is in flight; the stop path then reads the same shown reply. That reading must run and record,
    not be skipped as 'already read'."""
    written, _asked, oe, ts = circle

    async def toast(user=None, timeout=None):
        return dict(BOARD)

    monkeypatch.setattr(oe, "get_game_state", toast)

    async def stopped_mid_reading():
        started = asyncio.Event()

        async def hang(*a, **k):
            started.set()
            await asyncio.sleep(60)

        task = asyncio.ensure_future(ts.after_turn(REPLY, "o1573u", call=hang))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return await ts.after_turn(REPLY, "o1573u")  # the stop path, same reply

    assert asyncio.run(stopped_mid_reading()) == 1 and written == [[BO]]


def test_slice_3_a_reply_during_the_entrances_is_read_too(monkeypatch, circle):
    """ORW-1573 slice 3: before the circle is called (no speakers yet) the shown reply is read the same way; the engine decides who counts (only those who have walked in)."""
    written, asked, oe, ts = circle

    async def board(user=None, timeout=None):
        return dict(BOARD, premiere={"entrance": {"stage": "entrances", "index": 6, "total": 16, "arrivedNames": [ANA, BO, CY]}})

    monkeypatch.setattr(oe, "get_game_state", board)
    assert asyncio.run(ts.after_turn(REPLY, "o1573u")) == 1
    assert written == [[BO]] and len(asked) == 1
    assert ANA in asked[0].split("Passage:")[0], "no speaker is released yet, so every voiced arrival is asked about"


# ORW-1616 - the record follows what the player was actually shown: a draft reading holds a houseguest back; the reading of the shown reply tells the engine who is in it, and lets go of the rest.
def _spy(monkeypatch, oe):
    sent = []

    async def record(names, user=None, phase="final"):
        sent.append((phase, list(names)))
        return {"recorded": len(names), **({"retracted": 1} if phase == "final" and not names else {})}

    async def board(user=None, timeout=None):
        return dict(BOARD)

    monkeypatch.setattr(oe, "get_game_state", board)
    monkeypatch.setattr(oe, "record_toasts_shown", record)
    return sent


def test_a_draft_reading_holds_back_and_the_shown_reply_that_lacks_the_toast_lets_it_go(monkeypatch, circle):
    _written, _asked, oe, ts = circle
    sent = _spy(monkeypatch, oe)
    assert asyncio.run(ts.after_turn(REPLY, "o1573u", phase="draft")) == 1
    cut = "Ana Reed raises her glass. \"To good locks.\" Cy Moss clinks her glass against his and laughs."  # the one check rewrote the reply: Bo's toast is gone
    asyncio.run(ts.after_turn(cut, "o1573u"))
    assert sent == [("draft", [BO]), ("final", [])], "the draft holds Bo back; the shown reply does not hold his toast, so the engine is told to let him go"


def test_a_draft_reading_is_confirmed_by_a_shown_reply_that_keeps_the_toast(monkeypatch, circle):
    _written, _asked, oe, ts = circle
    sent = _spy(monkeypatch, oe)
    assert asyncio.run(ts.after_turn(REPLY, "o1573u", phase="draft")) == 1
    asyncio.run(ts.after_turn(REPLY, "o1573u"))  # the same words shown: still read (a draft is not a final)
    assert sent == [("draft", [BO]), ("final", [BO])]
    assert ts._DRAFT == {}, "nothing is held any more"


def test_a_final_reading_that_fails_keeps_the_hold_and_reads_again_next_turn_a_few_times_then_lets_go(monkeypatch, circle):
    _written, _asked, oe, ts = circle
    sent = _spy(monkeypatch, oe)
    assert asyncio.run(ts.after_turn(REPLY, "o1573u", phase="draft")) == 1

    async def down(*a, **k):
        raise TimeoutError("no model")

    for _ in range(ts.MAX_RETRIES):
        asyncio.run(ts.after_turn(REPLY, "o1573u", call=down))
        assert sent == [("draft", [BO])], "a reading that could not run tells nothing and holds on"
    asyncio.run(ts.after_turn(REPLY, "o1573u"))  # the retries are spent: the hold is let go (nothing was ever told)
    assert sent[-1] == ("final", []) and ts._DRAFT == {}


def test_a_failed_final_reading_that_reads_next_turn_confirms(monkeypatch, circle):
    _written, _asked, oe, ts = circle
    sent = _spy(monkeypatch, oe)
    assert asyncio.run(ts.after_turn(REPLY, "o1573u", phase="draft")) == 1

    async def down(*a, **k):
        raise TimeoutError("no model")

    asyncio.run(ts.after_turn(REPLY, "o1573u", call=down))
    asyncio.run(ts.after_turn(REPLY, "o1573u"))
    assert sent == [("draft", [BO]), ("final", [BO])]


def test_a_stop_while_the_engine_write_waits_lets_the_stop_path_read_the_same_reply(monkeypatch, circle):
    """ORW-1573 slice 1 (review of #4329): Stop can land after the reading finished but while the write to the engine has not gone out; nothing was recorded, so the reply must not stay marked as read."""
    written, _asked, oe, ts = circle

    async def board(user=None, timeout=None):
        return dict(BOARD)

    monkeypatch.setattr(oe, "get_game_state", board)
    real_record = oe.record_toasts_shown

    async def stopped_mid_write():
        started = asyncio.Event()

        async def hang(*a, **k):
            started.set()
            await asyncio.sleep(60)

        monkeypatch.setattr(oe, "record_toasts_shown", hang)
        task = asyncio.ensure_future(ts.after_turn(REPLY, "o1573u"))
        await started.wait()  # the reading is done and the write is waiting to go out
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        monkeypatch.setattr(oe, "record_toasts_shown", real_record)
        return await ts.after_turn(REPLY, "o1573u")  # the stop path, same reply

    assert asyncio.run(stopped_mid_write()) == 1 and written == [[BO]]

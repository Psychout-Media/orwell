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
    ts._RETRY.clear()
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
    assert ts._DRAFT == {}, "the local hold is cleared with it"


def test_a_draft_hold_is_settled_by_the_shown_reply_even_after_the_circle_has_moved_on(monkeypatch, circle):
    """ORW-1625: the draft held Bo back; by the time the shown reply is read the circle is over (the engine moved on). The hold is still settled: the engine is told to let him go (the
    final reading with no one in it) and the local hold is cleared, never left standing."""
    _written, _asked, oe, ts = circle
    sent = _spy(monkeypatch, oe)
    assert asyncio.run(ts.after_turn(REPLY, "o1573u", phase="draft")) == 1

    async def moved_on(user=None, timeout=None):
        return dict(BOARD, premiere={"entrance": {"stage": "done", "index": 16, "total": 16, "arrivedNames": [ANA, BO, CY], "speakers": []}})

    monkeypatch.setattr(oe, "get_game_state", moved_on)
    cut = "Ana Reed raises her glass. \"To good locks.\" Cy Moss clinks her glass against his and laughs."
    asyncio.run(ts.after_turn(cut, "o1573u"))
    assert sent == [("draft", [BO]), ("final", [])], sent
    assert ts._DRAFT == {}, "the local hold is cleared once the circle has moved on"


def test_a_draft_reading_is_confirmed_by_a_shown_reply_that_keeps_the_toast(monkeypatch, circle):
    _written, _asked, oe, ts = circle
    sent = _spy(monkeypatch, oe)
    assert asyncio.run(ts.after_turn(REPLY, "o1573u", phase="draft")) == 1
    asyncio.run(ts.after_turn(REPLY, "o1573u"))  # the same words shown: still read (a draft is not a final)
    assert sent == [("draft", [BO]), ("final", [BO])]
    assert ts._DRAFT == {}, "nothing is held any more"


def test_a_final_reading_that_fails_keeps_the_hold_and_is_read_again_at_the_next_message_then_given_up(monkeypatch, circle, caplog):
    _written, _asked, oe, ts = circle
    sent = _spy(monkeypatch, oe)
    assert asyncio.run(ts.after_turn(REPLY, "o1573u", phase="draft")) == 1

    async def down(*a, **k):
        raise TimeoutError("no model")

    monkeypatch.setattr("src.llm_core.llm_tool_call_async", down)
    reads = []

    async def counting_down(*a, **k):
        reads.append(1)
        raise TimeoutError("no model")

    monkeypatch.setattr("src.llm_core.llm_tool_call_async", counting_down)
    with caplog.at_level("INFO"):
        asyncio.run(ts.after_turn(REPLY, "o1573u"))  # the end of the turn: the reading cannot run; the hold stays
        for _ in range(ts.MAX_RETRIES):
            assert sent == [("draft", [BO])], "a reading that could not run tells nothing and holds on"
            asyncio.run(ts.retry_pending("o1573u"))
    assert len(reads) == 1 + ts.MAX_RETRIES, "the final reading is tried once and then retried MAX_RETRIES times, not fewer"
    assert sent[-1] == ("final", []) and ts._DRAFT == {} and ts._RETRY == {}, "the tries are spent: the hold is let go (nothing was ever told)"
    assert any("given up" in r.getMessage() for r in caplog.records), "the cap is logged"
    asyncio.run(ts.retry_pending("o1573u"))  # nothing left to retry: no loop
    assert len(sent) == 2


def test_orw1617_a_failed_reading_with_no_draft_is_read_at_the_next_message_and_recorded_then(monkeypatch, circle):
    written, asked, oe, ts = circle
    calls = {"n": 0}

    async def flaky(url, model, messages, tools, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise TimeoutError("utility model down")
        return [{"name": ts.TOOL_NAME, "arguments": {"toasts": [{"name": BO, "words": "Bo, welder, and here is"}]}}]

    monkeypatch.setattr("src.llm_core.llm_tool_call_async", flaky)

    async def board(user=None, timeout=None):
        return dict(BOARD)

    monkeypatch.setattr(oe, "get_game_state", board)
    assert asyncio.run(ts.after_turn(REPLY, "o1573u")) == 0 and written == [], "the first reading failed: nothing recorded yet"
    assert ts._RETRY, "the shown text is kept to read again"
    assert asyncio.run(ts.retry_pending("o1573u")) == 1 and written == [[BO]], "recorded at the next message, before anyone is released"
    assert ts._RETRY == {}
    assert asyncio.run(ts.retry_pending("o1573u")) == 0 and written == [[BO]], "nothing owed, nothing read again"


def test_orw1617_a_reading_that_keeps_failing_stops_at_the_cap_with_a_log_line(monkeypatch, circle, caplog):
    written, _asked, oe, ts = circle

    async def down(*a, **k):
        raise TimeoutError("utility model down")

    monkeypatch.setattr("src.llm_core.llm_tool_call_async", down)

    async def board(user=None, timeout=None):
        return dict(BOARD)

    monkeypatch.setattr(oe, "get_game_state", board)
    with caplog.at_level("INFO"):
        asyncio.run(ts.after_turn(REPLY, "o1573u"))
        for _ in range(ts.MAX_RETRIES + 3):
            asyncio.run(ts.retry_pending("o1573u"))
    assert written == [] and ts._RETRY == {}
    assert sum("given up" in r.getMessage() for r in caplog.records) == 1, "one line when it stops; no loop"


def test_orw1617_the_retry_reading_at_the_start_of_a_message_has_its_own_3_second_cap_and_the_first_keeps_8(monkeypatch, circle):
    written, _asked, oe, ts = circle
    seen = []

    async def slow(url, model, messages, tools, **kw):
        seen.append(kw.get("timeout"))
        raise TimeoutError("down")

    monkeypatch.setattr("src.llm_core.llm_tool_call_async", slow)

    async def board(user=None, timeout=None):
        return dict(BOARD)

    monkeypatch.setattr(oe, "get_game_state", board)
    assert (ts.TIMEOUT_S, ts.RETRY_TIMEOUT_S) == (8.0, 3.0)
    asyncio.run(ts.after_turn(REPLY, "o1573u"))
    asyncio.run(ts.retry_pending("o1573u"))
    assert seen == [8.0, 3.0], "the first reading keeps its 8 seconds; the retry reads under 3"


def test_orw1617_a_retry_that_outlasts_its_cap_is_cut_off_and_counts_as_a_failed_try(monkeypatch, circle):
    import time as _t
    _written, _asked, oe, ts = circle
    monkeypatch.setattr(ts, "RETRY_TIMEOUT_S", 0.05)

    async def hang(url, model, messages, tools, **kw):
        await asyncio.sleep(5)

    monkeypatch.setattr("src.llm_core.llm_tool_call_async", hang)

    async def board(user=None, timeout=None):
        return dict(BOARD)

    monkeypatch.setattr(oe, "get_game_state", board)
    ts._RETRY.clear()
    key = __import__("routes.chat_helpers", fromlist=["x"])._runway_key("o1573u")
    ts._RETRY[key] = [{"text": REPLY, "phase": "final", "tries": 1}]
    t0 = _t.monotonic()
    asyncio.run(ts.retry_pending("o1573u"))
    assert _t.monotonic() - t0 < 2, "the retry did not wait out the hung model"
    assert ts._RETRY[key][0]["tries"] == 2


def test_a_draft_that_cannot_be_read_does_not_spend_the_final_readings_retries(monkeypatch, circle):
    _written, _asked, oe, ts = circle
    sent = _spy(monkeypatch, oe)

    async def down(*a, **k):
        raise TimeoutError("no model")

    monkeypatch.setattr("src.llm_core.llm_tool_call_async", down)
    asyncio.run(ts.after_turn(REPLY, "o1573u", phase="draft"))
    assert ts._RETRY == {}, "a draft is not retried: the final reading of the same reply follows it"
    assert sent == []


def test_a_final_whose_engine_write_fails_after_a_good_reading_is_retried(monkeypatch, circle):
    _written, _asked, oe, ts = circle
    sent = _spy(monkeypatch, oe)
    assert asyncio.run(ts.after_turn(REPLY, "o1573u", phase="draft")) == 1
    good = oe.record_toasts_shown

    async def broken(names, user=None, phase="final"):
        raise ConnectionError("engine blip")

    monkeypatch.setattr(oe, "record_toasts_shown", broken)
    asyncio.run(ts.after_turn(REPLY, "o1573u"))
    assert ts._RETRY and ts._DRAFT, "the shown reply is kept and the hold stays"
    monkeypatch.setattr(oe, "record_toasts_shown", good)
    assert asyncio.run(ts.retry_pending("o1573u")) == 1
    assert sent[-1] == ("final", [BO]) and ts._DRAFT == {} and ts._RETRY == {}


def test_a_hold_the_engine_still_has_after_a_front_end_restart_is_settled_by_the_final_reading(monkeypatch, circle):
    _written, _asked, oe, ts = circle
    sent = _spy(monkeypatch, oe)

    async def board(user=None, timeout=None):
        return dict(BOARD, premiere={"entrance": dict(ENTRANCE, draftHeld=1)})

    monkeypatch.setattr(oe, "get_game_state", board)
    assert ts._DRAFT == {}, "this process remembers no draft"
    asyncio.run(ts.after_turn("The glasses go round and Ana Reed laughs.", "o1573u"))
    assert sent == [("final", [])], "the engine's own count of held houseguests is enough to settle them"


def test_another_replys_success_does_not_clear_an_owed_reading(monkeypatch, circle):
    _written, _asked, oe, ts = circle
    _spy(monkeypatch, oe)
    from routes import chat_helpers as ch
    key = ch._runway_key("o1573u")
    ts._RETRY[key] = [{"text": "an earlier reply", "phase": "final", "tries": 1}]
    asyncio.run(ts.after_turn(REPLY, "o1573u"))  # a different reply reads fine
    assert key in ts._RETRY, "the earlier reply is still owed its reading"


def test_the_same_reply_failing_in_both_end_of_turn_hooks_owes_one_reading_and_spends_one_try(monkeypatch, circle):
    _written, _asked, oe, ts = circle
    _spy(monkeypatch, oe)

    calls = []

    async def down(*a, **k):
        calls.append(1)
        raise TimeoutError("no model")

    monkeypatch.setattr("src.llm_core.llm_tool_call_async", down)
    asyncio.run(ts.after_turn(REPLY, "o1573u"))
    asyncio.run(ts.after_turn(REPLY, "o1573u"))  # the second end-of-turn hook reads the same reply
    assert len(calls) == 2, "both end-of-turn hooks attempted the read"
    ((owed,),) = ts._RETRY.values()
    assert owed["tries"] == 1


def test_a_retry_that_fails_on_the_engine_read_still_spends_its_try_and_stops_at_the_cap(monkeypatch, circle, caplog):
    written, _asked, oe, ts = circle
    _spy(monkeypatch, oe)

    async def down(*a, **k):
        raise TimeoutError("no model")

    monkeypatch.setattr("src.llm_core.llm_tool_call_async", down)
    asyncio.run(ts.after_turn(REPLY, "o1573u"))

    async def broken_board(user=None, timeout=None):
        raise ConnectionError("engine blip")

    monkeypatch.setattr(oe, "get_game_state", broken_board)
    with caplog.at_level("INFO"):
        for _ in range(ts.MAX_RETRIES + 3):
            asyncio.run(ts.retry_pending("o1573u"))
    assert ts._RETRY == {} and written == []
    assert sum("given up" in r.getMessage() for r in caplog.records) == 1


def test_a_different_reply_failing_starts_its_own_count_of_tries(monkeypatch, circle):
    """ORW-1617 (review): the retry count belongs to the reply; a new failing reply does not inherit the previous one's tries."""
    _written, _asked, oe, ts = circle
    from routes import chat_helpers as ch
    key = ch._runway_key("o1573u")
    ts._RETRY[key] = [{"text": "an earlier reply", "phase": "final", "tries": 2}]
    asyncio.run(ts._defer(key, "o1573u", REPLY, "final", "no model"))
    by_text = {e["text"]: e["tries"] for e in ts._RETRY[key]}
    assert by_text == {"an earlier reply": 2, REPLY: 1}, "the new reply has its own count, and the earlier reply is still owed its reading (it is not discarded)"


def test_a_season_reset_clears_the_pending_toast_marks_of_that_owner_only(circle):
    """ORW-1617 (review): the maps are keyed by owner, so without a reset hook a held draft or an owed reading of the old season would be retried against the next one."""
    _written, _asked, oe, ts = circle
    from routes import chat_helpers as ch
    mine, other = ch._runway_key("o1573u"), ch._runway_key("o1573other")
    for key in (mine, other):
        ts._LAST[key] = "a reply"; ts._DRAFT[key] = {"text": "a draft"}; ts._RETRY[key] = [{"text": "a reply", "phase": "final", "tries": 1}]
    for fn in list(oe._SEASON_RESET_LISTENERS):
        fn("o1573u")
    assert mine not in ts._LAST and mine not in ts._DRAFT and mine not in ts._RETRY
    assert other in ts._LAST and other in ts._DRAFT and other in ts._RETRY, "another owner's marks stay"


def test_both_end_of_turn_toast_hooks_read_one_shown_text():
    """ORW-1573/1616 (review): the mid-turn and end-of-turn hooks name the same source for 'the reply the player was shown': the check's final text when it ran, else the visible reply."""
    from src import agent_loop as al
    import inspect
    assert al._toasts_shown_text(False, ["a draft"], "the visible reply") == al._visible_move_narration("the visible reply")
    assert al._toasts_shown_text(True, ["the checked reply"], "an older draft") == al._oc_narration(["the checked reply"])
    src = inspect.getsource(al)
    assert src.count("_toasts_shown_text(_oc_on and _oc_done, round_texts, full_response)") == 2, "both hooks use the one source"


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


def test_a_reading_cut_short_by_stop_does_not_block_the_stop_path_reading_the_same_reply(monkeypatch, circle):
    """ORW-1625 (restored): Stop cancels the end-of-turn reading while the model call is in flight; the stop path then reads the same shown reply. That reading must run and record, not be skipped as 'already read'."""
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


def test_a_first_reading_that_fails_on_the_engine_state_read_is_owed_a_retry(monkeypatch, circle):
    """ORW-1629: an outage on the board read at the end of the first attempt used to lose the reply: only a forced retry was kept for the next message."""
    _written, _asked, oe, ts = circle

    async def down(user=None, timeout=None):
        raise ConnectionError("engine down")

    monkeypatch.setattr(oe, "get_game_state", down)
    assert asyncio.run(ts.after_turn(REPLY, "o1573u")) == 0
    from routes import chat_helpers as ch
    owed = ts._RETRY.get(ch._runway_key("o1573u")) or []
    assert [e["text"] for e in owed] == [REPLY], "the shown reply is read again at the next message"

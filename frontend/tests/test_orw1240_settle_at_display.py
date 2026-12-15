"""ORW-1240 (TC-5.7): a scene's consequence settles once the shown reply has stood for its window (or the player leaves), not when the next message arrives.

The reply is saved, its staged fold is anchored to the row, and a front-end timer (60 s by default) settles it with the same idempotent
settle the next turn would run. A "Try again" inside the window discards the fold as before (#1728). After the window the reply is
final: a "Try again" re-words it without changing what happened, so the turn never folds twice. Roles only, no names.
"""

import asyncio
import json
from pathlib import Path

from core.models import ChatMessage
from core.session_manager import SessionManager
from src import agent_loop as al
from src import fold_ledger as fl

OWNER = "owner-1240"


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


def setup_function(_fn=None):
    fl.clear_all()


def _capture(monkeypatch):
    applied = []

    async def fake_record(content, with_ids=None, kind=None, consequence=None, expected_beat_seq=None,
                          idempotency_key=None, felt_minutes=None, user=None, **_kw):
        applied.append({"content": content, "with_ids": with_ids, "key": idempotency_key})
        return {"recorded": True, "beatSeq": 10 + len(applied)}

    from routes import chat_helpers
    from src import orwell_engine as oe
    chat_helpers._LAST_BEAT_SEQ[OWNER] = 1
    monkeypatch.setattr(oe, "record_interaction", fake_record)
    monkeypatch.setenv("ORWELL_SETTLE_AT_DISPLAY_DELAY_S", "0")
    monkeypatch.delenv("ORWELL_SETTLE_AT_DISPLAY", raising=False)
    monkeypatch.delenv("ORWELL_FLAGS_OFF", raising=False)
    return applied


def _session(sid):
    sm = SessionManager()
    sm.create_session(sid, "n", "http://x", "m", owner=OWNER)
    return sm


def _last_row(sid):
    from core import database as db
    s = db.SessionLocal()
    try:
        return (s.query(db.ChatMessage).filter(db.ChatMessage.session_id == sid)
                .order_by(db.ChatMessage.seq.desc()).first().id)
    finally:
        s.close()


def _turn(sm, sid, content, key, ids=("npc:3",), new_message=True):
    """One shown turn: a player message begins it, the belt stages mid-generation, the route saves the reply and anchors the fold."""
    if new_message:
        sm.add_message(sid, ChatMessage("user", "the player talks", metadata={}))
    fl.begin_turn(OWNER, sid)
    fl.stage_pending_fold(OWNER, sid, content=content, with_ids=list(ids), kind="bonding", consequence=None,
                          felt_minutes=None, idempotency_key=key)
    sm.add_message(sid, ChatMessage("assistant", content, metadata={}))
    row_id = _last_row(sid)
    fl.attach_row_anchor(OWNER, sid, row_id)
    return row_id


def _try_again(sm, sid, row):
    """The "Try again" route: truncate the reply's row (and every later one), discard the folds anchored there."""
    keep = sm.keep_count_before_message(sid, row)
    sm.truncate_messages(sid, keep)
    fl.discard_pending_fold(OWNER, sid, keep)
    return fl.truncate_marked_settled(OWNER, sid)


async def _shown(sid, row=None):
    task = al.schedule_settle_at_display(OWNER, sid, row_anchor=row)
    assert task is not None, "a staged, anchored fold schedules a settle at display"
    await task


def test_a_shown_reply_settles_without_a_next_message(monkeypatch):
    applied = _capture(monkeypatch)
    sid = "orw1240-shown"
    sm = _session(sid)
    _turn(sm, sid, "the shown scene", "k-shown")
    _run(_shown(sid))
    assert [a["content"] for a in applied] == ["the shown scene"]
    assert applied[0]["key"] == "k-shown", "the stage-time idempotency key rides to the engine unchanged"
    assert not fl.has_pending_fold(OWNER, sid)
    _run(al._settle_pending_fold(OWNER, sid))  # the next message's settle finds nothing left
    assert len(applied) == 1


def test_the_window_holds_the_fold_until_it_ends(monkeypatch):
    """A controlled clock: the timer asks for the configured 60 s, the fold stays staged while it waits, and settles when it ends."""
    applied = _capture(monkeypatch)
    monkeypatch.delenv("ORWELL_SETTLE_AT_DISPLAY_DELAY_S")
    asked, release = [], asyncio.Event()

    async def fake_sleep(seconds):
        asked.append(seconds)
        await release.wait()

    monkeypatch.setattr(al, "_display_settle_sleep", fake_sleep)
    sid = "orw1240-window"
    sm = _session(sid)
    row = _turn(sm, sid, "the shown scene", "k-1")

    async def _go():
        task = al.schedule_settle_at_display(OWNER, sid, row_anchor=row)
        for _ in range(5):
            await asyncio.sleep(0)
        assert asked == [60.0], "the window is the configured 60 s"
        assert applied == [] and fl.has_pending_fold(OWNER, sid), "inside the window the fold stays staged"
        release.set()
        await task

    _run(_go())
    assert [a["content"] for a in applied] == ["the shown scene"]


def test_a_draft_whose_row_is_not_saved_never_settles_at_display(monkeypatch):
    applied = _capture(monkeypatch)
    sid = "orw1240-draft"
    sm = _session(sid)
    _turn(sm, sid, "the shown scene", "k-1")
    fl.stage_pending_fold(OWNER, sid, content="an unseen draft", with_ids=["npc:3"], kind="bonding",
                          consequence=None, felt_minutes=None, idempotency_key="k-draft")
    _run(al._settle_pending_fold(OWNER, sid, at_display=True))
    assert [a["content"] for a in applied] == ["the shown scene"]
    assert fl.pending_fold_count(OWNER, sid) == 1, "the draft stays staged for its own reply"


def test_try_again_inside_the_window_discards_the_fold(monkeypatch):
    applied = _capture(monkeypatch)
    sid = "orw1240-early-regen"
    sm = _session(sid)
    row = _turn(sm, sid, "take one", "k-1")
    assert _try_again(sm, sid, row) is False, "nothing had settled, so no mark"
    _run(al._settle_pending_fold(OWNER, sid, at_display=True))
    assert applied == []
    row2 = _turn(sm, sid, "take two", "k-2", new_message=False)
    _run(_shown(sid, row2))
    assert [a["content"] for a in applied] == ["take two"]


def test_try_again_again_and_again_after_the_settle_never_folds_the_turn_twice(monkeypatch):
    applied = _capture(monkeypatch)
    sid = "orw1240-late-regen"
    sm = _session(sid)
    row = _turn(sm, sid, "take one (shown)", "k-1")
    _run(_shown(sid, row))
    for n in (2, 3, 4):  # three late "Try again"s of the same turn
        assert _try_again(sm, sid, row) is True
        row = _turn(sm, sid, f"take {n}", f"k-{n}", new_message=False)
        assert fl.consume_staged_this_turn(OWNER, sid) is True, "the E22 guard still stands down for the re-told turn"
        assert not fl.has_pending_fold(OWNER, sid), f"re-tell {n} stages no second fold"
    assert [a["content"] for a in applied] == ["take one (shown)"]
    row = _turn(sm, sid, "the next turn", "k-next")  # a genuinely new player message folds normally
    _run(_shown(sid, row))
    assert [a["content"] for a in applied] == ["take one (shown)", "the next turn"]


def test_a_re_tell_that_never_saves_does_not_cost_the_next_turn_its_fold(monkeypatch):
    applied = _capture(monkeypatch)
    sid = "orw1240-unsaved-retell"
    sm = _session(sid)
    row = _turn(sm, sid, "take one (shown)", "k-1")
    _run(_shown(sid, row))
    assert _try_again(sm, sid, row) is True
    assert fl.begin_turn(OWNER, sid) is True  # the re-tell starts and errors before its reply is saved
    row = _turn(sm, sid, "the next turn", "k-next")  # the player's next message
    assert fl.has_pending_fold(OWNER, sid)
    _run(_shown(sid, row))
    assert [a["content"] for a in applied] == ["take one (shown)", "the next turn"]


def test_a_display_settle_that_did_not_commit_leaves_the_replacement_its_fold(monkeypatch):
    """The player presses "Try again" while the display settle waits on the engine, and the engine then refuses the write: nothing settled."""
    applied = _capture(monkeypatch)
    sid = "orw1240-failed-inflight"
    sm = _session(sid)
    row = _turn(sm, sid, "take one", "k-1")

    async def truncate_then_fail(*a, **k):
        assert _try_again(sm, sid, row) is True  # the truncate lands while the commit is in flight
        raise RuntimeError("engine refused")

    from src import orwell_engine as oe
    real = oe.record_interaction
    monkeypatch.setattr(oe, "record_interaction", truncate_then_fail)
    _run(al._settle_pending_fold(OWNER, sid, at_display=True))
    monkeypatch.setattr(oe, "record_interaction", real)
    assert not fl.is_superseded_settled(OWNER, sid)
    row2 = _turn(sm, sid, "take two", "k-2", new_message=False)
    _run(_shown(sid, row2))  # the requeued take-one entry's row is gone (dropped); take two folds
    assert [a["content"] for a in applied] == ["take two"]


def test_a_timer_settles_only_its_own_reply(monkeypatch):
    """The first reply's timer is still waiting when the player re-tells it inside the window; that old timer must not settle the
    re-told reply early (it gets its own full window)."""
    applied = _capture(monkeypatch)
    monkeypatch.setenv("ORWELL_SETTLE_AT_DISPLAY_DELAY_S", "60")
    release = asyncio.Event()

    async def fake_sleep(_s):
        await release.wait()

    monkeypatch.setattr(al, "_display_settle_sleep", fake_sleep)
    sid = "orw1240-own-timer"
    sm = _session(sid)
    row1 = _turn(sm, sid, "take one", "k-1")

    async def _go():
        old = al.schedule_settle_at_display(OWNER, sid, row_anchor=row1)
        await asyncio.sleep(0)
        _try_again(sm, sid, row1)
        row2 = _turn(sm, sid, "take two", "k-2", new_message=False)
        al._SETTLE_TIMERS.clear()  # keep the old timer alive (no replacement) to prove its own binding
        release.set()
        await old
        assert applied == [] and fl.has_entry_anchored(OWNER, sid, row2), "the old timer settled nothing"
        monkeypatch.setattr(al, "_display_settle_sleep", asyncio.sleep)
        await al.schedule_settle_at_display(OWNER, sid, row_anchor=row2, delay=0)

    _run(_go())
    assert [a["content"] for a in applied] == ["take two"]


def test_the_conversation_tether_survives_the_display_settle(monkeypatch):
    """ORW-1159: the next message tells the engine who was in the conversation; it used to read them off the staged fold."""
    _capture(monkeypatch)
    sid = "orw1240-tether"
    sm = _session(sid)
    _turn(sm, sid, "a talk", "k-1", ids=("npc:3", "npc:5"))
    _run(_shown(sid))
    assert not fl.has_pending_fold(OWNER, sid)
    assert fl.pending_fold_with_ids(OWNER, sid) == ["npc:3", "npc:5"]
    fl.begin_turn(OWNER, sid)  # the next message's turn begins (after it read the tether)
    assert fl.pending_fold_with_ids(OWNER, sid) == []


def test_an_older_row_edit_after_the_next_message_behaves_as_before(monkeypatch):
    applied = _capture(monkeypatch)
    sid = "orw1240-older-edit"
    sm = _session(sid)
    row = _turn(sm, sid, "turn one", "k-1")
    _run(_shown(sid, row))
    fl.begin_turn(OWNER, sid)  # the next message arrives: the window is over
    assert _try_again(sm, sid, row) is False
    assert not fl.is_superseded_settled(OWNER, sid)
    assert len(applied) == 1


def test_a_truncate_saves_only_when_it_set_the_mark(monkeypatch):
    _capture(monkeypatch)
    sid = "orw1240-save-on-change"
    sm = _session(sid)
    row = _turn(sm, sid, "take one", "k-1")
    _run(_shown(sid, row))
    assert _try_again(sm, sid, row) is True
    sm.add_message(sid, ChatMessage("assistant", "a later row", metadata={}))
    assert _try_again(sm, sid, _last_row(sid)) is False, "the mark was already set: this truncate changed nothing"
    src = (Path(__file__).resolve().parent.parent / "routes" / "history_routes.py").read_text()
    assert "_fl.truncate_marked_settled(" in src and "is_superseded_settled(" not in src


def test_a_restart_between_the_settle_and_a_late_try_again_never_folds_the_turn_twice(monkeypatch, tmp_path):
    from src import belt_state_persist as bsp
    monkeypatch.setattr(bsp, "BELT_STATE_PATH", tmp_path / "belt.json")
    applied = _capture(monkeypatch)
    sid = "orw1240-restart"
    sm = _session(sid)
    row = _turn(sm, sid, "take one (shown)", "k-1", ids=("npc:3", "npc:5"))
    _run(_shown(sid, row))  # the display settle writes the ledger to disk itself
    assert len(applied) == 1 and bsp.BELT_STATE_PATH.exists()
    fl.clear_all()  # the restart: every in-memory store is gone
    assert bsp.restore() >= 1
    assert fl._LAST_SETTLED.get((OWNER, sid)) == row
    assert fl.pending_fold_with_ids(OWNER, sid) == ["npc:3", "npc:5"], "the conversation tether survives the restart"
    assert _try_again(sm, sid, row) is True
    bsp.save_now()  # the truncate route saves when it set the mark
    fl.clear_all()  # a second restart, after the truncate and before the re-told take
    bsp.restore()
    assert fl.is_superseded_settled(OWNER, sid)
    assert fl.begin_turn(OWNER, sid) is True
    bsp.save_now()
    fl.clear_all()  # a third, mid re-tell
    bsp.restore()
    fl.stage_pending_fold(OWNER, sid, content="take two", with_ids=["npc:3"], kind="bonding",
                          consequence=None, felt_minutes=None, idempotency_key="k-2")
    assert not fl.has_pending_fold(OWNER, sid)
    _run(al._settle_pending_fold(OWNER, sid))
    assert [a["content"] for a in applied] == ["take one (shown)"]


def test_a_season_reset_writes_the_cleared_settled_state(monkeypatch, tmp_path):
    from src import belt_state_persist as bsp
    from src import orwell_engine as oe
    monkeypatch.setattr(bsp, "BELT_STATE_PATH", tmp_path / "belt.json")
    fl._LAST_SETTLED[(OWNER, "c")] = "row"
    fl._SUPERSEDED_SETTLED[(OWNER, "c")] = "row"
    fl._SETTLED_TETHER[(OWNER, "c")] = ["npc:3"]
    bsp.save_now()
    oe._notify_season_reset(OWNER)
    saved = json.loads(bsp.BELT_STATE_PATH.read_text())
    assert not [i for i in saved.get("settled", []) if i.get("owner") == OWNER], "a restart must not bring back last season's marks"


def test_the_reply_waits_for_the_window_and_settles_at_once_when_the_player_leaves(monkeypatch):
    applied = _capture(monkeypatch)
    monkeypatch.setenv("ORWELL_SETTLE_AT_DISPLAY_DELAY_S", "60")
    sid = "orw1240-leave"
    sm = _session(sid)
    row = _turn(sm, sid, "the shown scene", "k-1")

    async def _go():
        waiting = al.schedule_settle_at_display(OWNER, sid, row_anchor=row)
        await asyncio.sleep(0.05)
        assert applied == [], "inside the window nothing has settled yet"
        assert await al.settle_at_display_now(OWNER, sid) is True
        await asyncio.sleep(0)
        assert waiting.cancelled(), "the waiting timer is replaced, never left to fire later"
        assert await al.settle_at_display_now(OWNER, sid) is False, "idempotent: nothing left"

    _run(_go())
    assert [a["content"] for a in applied] == ["the shown scene"]


def test_closing_one_window_keeps_the_chat_s_window_and_the_last_one_settles(monkeypatch):
    from routes import ws_routes as ws
    applied = _capture(monkeypatch)
    monkeypatch.setattr(ws, "_LEAVE_GRACE_S", 0)
    sid = "orw1240-two-windows"
    sm = _session(sid)
    _turn(sm, sid, "the shown scene", "k-1")
    a, b = object(), object()
    ws._bind_socket(OWNER, a, None, sid)
    ws._bind_socket(OWNER, b, None, sid)

    async def _go():
        ws._bind_socket(OWNER, a, sid, None)  # one window closes
        assert ws._settle_when_the_player_left(OWNER, sid) is None, "another window still holds the chat"
        ws._bind_socket(OWNER, b, sid, None)  # the last one closes
        task = ws._settle_when_the_player_left(OWNER, sid)
        assert task is not None
        await task

    _run(_go())
    assert [x["content"] for x in applied] == ["the shown scene"]


def test_a_reconnect_inside_the_grace_keeps_the_window(monkeypatch):
    from routes import ws_routes as ws
    applied = _capture(monkeypatch)
    monkeypatch.setattr(ws, "_LEAVE_GRACE_S", 0.05)
    sid = "orw1240-reconnect"
    sm = _session(sid)
    _turn(sm, sid, "the shown scene", "k-1")
    old, new = object(), object()
    ws._bind_socket(OWNER, old, None, sid)

    async def _go():
        ws._bind_socket(OWNER, old, sid, None)
        task = ws._settle_when_the_player_left(OWNER, sid)
        ws._bind_socket(OWNER, new, None, sid)  # the page reconnects
        await task
        ws._bind_socket(OWNER, new, sid, None)

    _run(_go())
    assert applied == [] and fl.has_pending_fold(OWNER, sid)


def test_every_user_facing_deletion_settles_first(monkeypatch):
    applied = _capture(monkeypatch)
    sid = "orw1240-delete"
    sm = _session(sid)
    _turn(sm, sid, "the shown scene", "k-1")
    assert _run(al.settle_before_delete(OWNER, sid)) is True
    assert _run(al.settle_before_delete(OWNER, sid)) is False, "idempotent"
    assert [x["content"] for x in applied] == ["the shown scene"]
    root = Path(__file__).resolve().parent.parent
    sess = (root / "routes" / "session_routes.py").read_text()
    single = sess.index("_settle_shown_reply_before_delete(request, sid)  # ORW-1240")
    assert single < sess.index("if session_manager.delete_session(sid):", single)
    bulk = sess.index("await settle_before_delete(effective_user(request), sid)")
    assert bulk < sess.index("if session_manager.delete_session(sid):", bulk)
    tool = (root / "src" / "ai_interaction.py").read_text()
    t = tool.index("await settle_before_delete(owner, target_sid)")
    assert t < tool.index("_session_manager.delete_session(target_sid)", t)
    ws = (root / "routes" / "ws_routes.py").read_text()
    assert "_rebind_socket(user, sock_token, sock.get(\"canonical\"), None)" in ws


def test_a_failed_display_settle_requeues_and_marks_nothing_settled(monkeypatch):
    _capture(monkeypatch)
    sid = "orw1240-fail"
    sm = _session(sid)
    _turn(sm, sid, "a talk", "k-1")

    async def boom(*a, **k):
        raise RuntimeError("engine blip")

    from src import orwell_engine as oe
    monkeypatch.setattr(oe, "record_interaction", boom)
    _run(al._settle_pending_fold(OWNER, sid, at_display=True))
    assert fl.pending_fold_count(OWNER, sid) == 1
    assert (OWNER, sid) not in fl._LAST_SETTLED


def test_a_season_reset_cancels_a_waiting_display_settle(monkeypatch):
    applied = _capture(monkeypatch)
    monkeypatch.setenv("ORWELL_SETTLE_AT_DISPLAY_DELAY_S", "60")
    sid = "orw1240-reset-timer"
    sm = _session(sid)
    _turn(sm, sid, "last season's scene", "k-1")

    async def _go():
        task = al.schedule_settle_at_display(OWNER, sid)
        from src import orwell_engine as oe
        oe._notify_season_reset(OWNER)
        await asyncio.sleep(0)
        assert task.cancelled()

    _run(_go())
    assert applied == []
    assert al._belt_key(OWNER) not in al._SETTLE_TIMERS and al._belt_key(OWNER) not in al._SETTLE_LOCKS


def test_the_setting(monkeypatch):
    from src.settings import settle_at_display_delay_s
    monkeypatch.delenv("ORWELL_FLAGS_OFF", raising=False)
    monkeypatch.delenv("ORWELL_SETTLE_AT_DISPLAY", raising=False)
    monkeypatch.delenv("ORWELL_SETTLE_AT_DISPLAY_DELAY_S", raising=False)
    assert settle_at_display_delay_s() == 60.0
    for bad in ("nan", "soon"):
        monkeypatch.setenv("ORWELL_SETTLE_AT_DISPLAY_DELAY_S", bad)
        assert settle_at_display_delay_s() == 60.0
    monkeypatch.delenv("ORWELL_SETTLE_AT_DISPLAY_DELAY_S")
    monkeypatch.setenv("ORWELL_SETTLE_AT_DISPLAY", "0")
    assert settle_at_display_delay_s() is None
    monkeypatch.delenv("ORWELL_SETTLE_AT_DISPLAY")
    monkeypatch.setenv("ORWELL_FLAGS_OFF", "1")
    assert settle_at_display_delay_s() is None
    fl.stage_pending_fold(OWNER, "s-off", content="x", with_ids=["npc:3"], kind="bonding", consequence=None,
                          felt_minutes=None, idempotency_key="k")
    assert al.schedule_settle_at_display(OWNER, "s-off") is None


def test_a_season_reset_drops_the_display_settle_state():
    fl._LAST_SETTLED[(OWNER, "c")] = "row"
    fl._SUPERSEDED_SETTLED[(OWNER, "c")] = "row"
    fl._RETELLING[(OWNER, "c")] = "row"
    fl._SETTLED_TETHER[(OWNER, "c")] = ["npc:3"]
    fl._SETTLED_TETHER[("other", "c")] = ["npc:4"]
    fl.forget_owner(OWNER)
    for store in (fl._LAST_SETTLED, fl._SUPERSEDED_SETTLED, fl._RETELLING, fl._SETTLED_TETHER):
        assert (OWNER, "c") not in store
    assert fl._SETTLED_TETHER[("other", "c")] == ["npc:4"], "another owner's state is never touched"


def test_the_route_schedules_the_settle_for_the_saved_reply():
    src = (Path(__file__).resolve().parent.parent / "routes" / "chat_routes.py").read_text()
    anchor = src.index("_fl.attach_row_anchor(ctx.user, session, _saved_id)")
    sched = src.index("schedule_settle_at_display(ctx.user, session, row_anchor=_saved_id)")
    assert 0 < sched - anchor < 1200
    helpers = (Path(__file__).resolve().parent.parent / "routes" / "chat_helpers.py").read_text()
    assert "await _begin_turn_locked(user, session_id)" in helpers


# ── second review round ─────────────────────────────────────────────────────────────────────────────

def test_a_reply_with_no_fold_still_settles_an_older_queued_one(monkeypatch):
    """The next turn's settle failed, so an older shown reply's fold is still queued; the new reply staged nothing. Its timer must
    settle the older fold rather than skip the queue because no entry carries the new reply's row."""
    applied = _capture(monkeypatch)
    sid = "orw1240-older-queued"
    sm = _session(sid)
    _turn(sm, sid, "the older scene", "k-1")  # its own settle failed: still queued, anchored
    sm.add_message(sid, ChatMessage("user", "the player talks", metadata={}))
    sm.add_message(sid, ChatMessage("assistant", "a reply with no scene", metadata={}))
    new_row = _last_row(sid)
    fl.attach_row_anchor(OWNER, sid, new_row)  # nothing staged this turn: the older entry keeps its own anchor
    _run(_shown(sid, new_row))
    assert [a["content"] for a in applied] == ["the older scene"]


def test_an_unsaved_draft_ahead_does_not_hold_back_the_shown_reply(monkeypatch):
    applied = _capture(monkeypatch)
    sid = "orw1240-draft-ahead"
    sm = _session(sid)
    # A turn staged a fold and never saved its reply (no anchor), and the next settle did not take it.
    fl.stage_pending_fold(OWNER, sid, content="a draft never shown", with_ids=["npc:3"], kind="bonding",
                          consequence=None, felt_minutes=None, idempotency_key="k-draft")
    sm.add_message(sid, ChatMessage("user", "the player talks", metadata={}))
    fl.stage_pending_fold(OWNER, sid, content="the shown scene", with_ids=["npc:3"], kind="bonding",
                          consequence=None, felt_minutes=None, idempotency_key="k-shown")
    sm.add_message(sid, ChatMessage("assistant", "the shown scene", metadata={}))
    row = _last_row(sid)
    assert fl.attach_row_anchor(OWNER, sid, row) is True  # anchors the tail (the shown reply's fold) only
    _run(_shown(sid, row))
    assert [a["content"] for a in applied] == ["the shown scene"]
    assert [e["content"] for e in fl._PENDING[(OWNER, sid)]] == ["a draft never shown"], "the draft stays queued for the next message"


def test_moving_a_socket_to_another_chat_settles_the_chat_it_left(monkeypatch):
    from routes import ws_routes as ws
    applied = _capture(monkeypatch)
    monkeypatch.setattr(ws, "_LEAVE_GRACE_S", 0)
    sid = "orw1240-rebind"
    sm = _session(sid)
    _turn(sm, sid, "the shown scene", "k-1")
    tok = object()
    ws._bind_socket(OWNER, tok, None, sid)

    async def _go():
        task = ws._rebind_socket(OWNER, tok, sid, "another-chat")
        assert task is not None, "the chat this socket left has no socket now"
        await task
        ws._rebind_socket(OWNER, tok, "another-chat", None)

    _run(_go())
    assert [a["content"] for a in applied] == ["the shown scene"]


def test_a_failed_truncate_save_is_retried(monkeypatch):
    """The truncate set the settled mark but its write failed: the route retries the save, so the mark still reaches the disk."""
    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient
    from routes import history_routes
    from src import belt_state_persist as bsp
    _capture(monkeypatch)
    sid = "orw1240-save-retry"
    sm = _session(sid)
    row = _turn(sm, sid, "take one", "k-1")
    _run(_shown(sid, row))
    retried = []
    monkeypatch.setattr(bsp, "save_now", lambda *a, **k: False)
    monkeypatch.setattr(bsp, "save_soon", lambda: retried.append("timer-thread"))
    monkeypatch.setattr(bsp, "retry_save_on_loop", lambda *a, **k: retried.append("loop"))
    app = FastAPI()

    @app.middleware("http")
    async def stamp(request: Request, call_next):
        request.state.current_user = OWNER
        request.state.api_token = True
        request.state.api_token_owner = OWNER
        return await call_next(request)

    app.include_router(history_routes.setup_history_routes(sm))
    resp = TestClient(app, raise_server_exceptions=False).post(f"/api/session/{sid}/truncate", json={"truncate_from_id": row})
    assert resp.status_code == 200 and resp.json()["truncated"] is True
    assert fl.is_superseded_settled(OWNER, sid)
    assert retried == ["loop"], "a failed write of the mark is retried, its snapshot taken on the loop (never the timer thread)"


def test_save_now_reports_a_failed_write(monkeypatch, tmp_path):
    from src import belt_state_persist as bsp
    monkeypatch.setattr(bsp, "BELT_STATE_PATH", tmp_path / "belt.json")
    assert bsp.save_now() is True

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(bsp, "atomic_write_json", boom)
    assert bsp.save_now() is False


def test_the_save_retry_snapshots_on_the_loop_thread(monkeypatch, tmp_path):
    """The fold ledger has no lock and changes only on the event loop, so the retry's snapshot is taken there; only the write leaves it."""
    import threading
    from src import belt_state_persist as bsp
    monkeypatch.setattr(bsp, "BELT_STATE_PATH", tmp_path / "belt.json")
    snap_threads, writes = [], []
    real_prepare = bsp.prepare_save

    def watched_prepare():
        snap_threads.append(threading.current_thread() is threading.main_thread())
        return real_prepare()

    monkeypatch.setattr(bsp, "prepare_save", watched_prepare)
    monkeypatch.setattr(bsp, "save_now", lambda prepared=None: writes.append(prepared) or True)

    async def _go():
        bsp.retry_save_on_loop(delay=0)
        for _ in range(50):
            if writes:
                break
            await asyncio.sleep(0.01)

    _run(_go())
    assert snap_threads == [True], "the retry's snapshot is taken on the loop's own thread"
    assert len(writes) == 1 and writes[0] is not None, "the write gets that snapshot (never a fresh one off the loop)"


def test_a_truncate_during_the_display_settle_still_discards_a_draft_ahead(monkeypatch):
    """An unsaved draft sits ahead of the shown reply. While the shown reply's fold is with the engine the player presses "Try again": the
    truncate must still see the draft and discard it (an unanchored entry never survives a truncate), so it cannot come back and fold later."""
    applied = _capture(monkeypatch)
    sid = "orw1240-draft-truncated"
    sm = _session(sid)
    fl.stage_pending_fold(OWNER, sid, content="a draft never shown", with_ids=["npc:3"], kind="bonding",
                          consequence=None, felt_minutes=None, idempotency_key="k-draft")
    sm.add_message(sid, ChatMessage("user", "the player talks", metadata={}))
    fl.stage_pending_fold(OWNER, sid, content="the shown scene", with_ids=["npc:3"], kind="bonding",
                          consequence=None, felt_minutes=None, idempotency_key="k-shown")
    sm.add_message(sid, ChatMessage("assistant", "the shown scene", metadata={}))
    row = _last_row(sid)
    fl.attach_row_anchor(OWNER, sid, row)
    from src import orwell_engine as oe
    real = oe.record_interaction

    async def truncate_during(content, *a, **k):
        _try_again(sm, sid, row)  # the "Try again" lands while this commit is in flight
        return await real(content, *a, **k)

    monkeypatch.setattr(oe, "record_interaction", truncate_during)
    _run(al._settle_pending_fold(OWNER, sid, at_display=True, upto_anchor=row))
    assert not fl.has_pending_fold(OWNER, sid), "the truncated draft never comes back"
    _run(al._settle_pending_fold(OWNER, sid))  # the next message's settle
    assert [a["content"] for a in applied] == ["the shown scene"]


# ── takeover round (review: failed scenes keep their order; begin_turn under the per-chat lock) ─────────────────────────────

def test_a_failed_scene_is_restored_ahead_of_newer_scenes(monkeypatch):
    """[draft, older, newer] queued. The display settle takes `older`; while the engine call waits, a truncate of a later row discards the
    draft but keeps `newer`; the call fails. `older` must go back AHEAD of `newer` (an index captured before the call would put it behind)."""
    _capture(monkeypatch)
    sid = "orw1240-failed-order"
    sm = _session(sid)
    fl.stage_pending_fold(OWNER, sid, content="a draft never shown", with_ids=["npc:3"], kind="bonding",
                          consequence=None, felt_minutes=None, idempotency_key="k-draft")
    sm.add_message(sid, ChatMessage("user", "the player talks", metadata={}))
    fl.stage_pending_fold(OWNER, sid, content="the older scene", with_ids=["npc:3"], kind="bonding",
                          consequence=None, felt_minutes=None, idempotency_key="k-older")
    sm.add_message(sid, ChatMessage("assistant", "the older scene", metadata={}))
    older_row = _last_row(sid)
    assert fl.attach_row_anchor(OWNER, sid, older_row) is True
    newer_row = _turn(sm, sid, "the newer scene", "k-newer")
    sm.add_message(sid, ChatMessage("user", "a later message", metadata={}))
    later_row = _last_row(sid)
    assert [e["content"] for e in fl._PENDING[(OWNER, sid)]] == ["a draft never shown", "the older scene", "the newer scene"]

    async def truncate_then_fail(*a, **k):
        keep = sm.keep_count_before_message(sid, later_row)
        sm.truncate_messages(sid, keep)
        fl.discard_pending_fold(OWNER, sid, keep)  # drops the unanchored draft, keeps both anchored scenes
        raise RuntimeError("engine blip")

    from src import orwell_engine as oe
    monkeypatch.setattr(oe, "record_interaction", truncate_then_fail)
    _run(al._settle_pending_fold(OWNER, sid, at_display=True, upto_anchor=older_row))
    assert [e["content"] for e in fl._PENDING[(OWNER, sid)]] == ["the older scene", "the newer scene"]
    assert newer_row != older_row


def test_a_try_again_overlapping_a_failing_display_settle_keeps_its_own_fold(monkeypatch):
    """Two overlapping requests on one chat: the display settle of the shown reply is with the engine, and the player's "Try again" request
    begins its turn meanwhile. The engine then fails, so the shown reply's consequence never landed: the re-told reply must stage its own fold.
    Without the per-chat lock the retry reads the settle's provisional mark, counts as a re-tell and stages nothing (the turn gets no fold)."""
    applied = _capture(monkeypatch)
    sid = "orw1240-overlap"
    sm = _session(sid)
    row = _turn(sm, sid, "the shown scene", "k-1")
    entered, fail_now = asyncio.Event(), asyncio.Event()

    async def slow_fail(*a, **k):
        entered.set()
        await fail_now.wait()
        raise RuntimeError("engine blip")

    from src import orwell_engine as oe
    monkeypatch.setattr(oe, "record_interaction", slow_fail)

    async def retry_request():
        await al.begin_turn_locked(OWNER, sid)  # the "Try again" request's turn begins
        fl.stage_pending_fold(OWNER, sid, content="the re-told scene", with_ids=["npc:3"], kind="bonding", consequence=None,
                              felt_minutes=None, idempotency_key="k-2")
        sm.add_message(sid, ChatMessage("assistant", "the re-told scene", metadata={}))
        fl.attach_row_anchor(OWNER, sid, _last_row(sid))

    async def _go():
        settle = asyncio.get_running_loop().create_task(al._settle_pending_fold(OWNER, sid, at_display=True, upto_anchor=row))
        await entered.wait()
        _try_again(sm, sid, row)  # the truncate lands while the settle is with the engine
        retry = asyncio.get_running_loop().create_task(retry_request())
        for _ in range(5):
            await asyncio.sleep(0)
        fail_now.set()
        await settle
        await retry

    _run(_go())
    assert applied == []
    assert "the re-told scene" in [e["content"] for e in fl._PENDING.get((OWNER, sid), [])], "the re-told reply carries the turn's fold"

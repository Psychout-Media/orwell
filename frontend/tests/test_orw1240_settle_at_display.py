"""ORW-1240 (TC-5.7): a scene's consequence settles once the shown reply has stood for its window (or the player leaves), not when the next message arrives.

The reply is saved, its staged fold is anchored to the row, and a short front-end timer settles it with the same idempotent
settle the next turn would run. A "Try again" inside the window discards the fold as before (#1728). A "Try again" after
it keeps the shown take's fold and the re-told take folds nothing: at most one fold per turn. Roles only, no names.
"""

import asyncio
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


def _turn(sm, sid, content, key, ids=("npc:3",)):
    """One shown turn: the belt stages mid-generation, the route saves the reply and anchors the fold to its row."""
    fl.stage_pending_fold(OWNER, sid, content=content, with_ids=list(ids), kind="bonding", consequence=None,
                          felt_minutes=None, idempotency_key=key)
    sm.add_message(sid, ChatMessage("user", "the player talks", metadata={}))
    sm.add_message(sid, ChatMessage("assistant", "the scene", metadata={}))
    from core import database as db
    s = db.SessionLocal()
    try:
        row_id = (s.query(db.ChatMessage).filter(db.ChatMessage.session_id == sid)
                  .order_by(db.ChatMessage.seq.desc()).first().id)
    finally:
        s.close()
    assert fl.attach_row_anchor(OWNER, sid, row_id) is True
    return row_id


async def _shown(sid):
    task = al.schedule_settle_at_display(OWNER, sid)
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
    # The next message's settle finds nothing left: never a second fold.
    _run(al._settle_pending_fold(OWNER, sid))
    assert len(applied) == 1


def test_a_draft_whose_row_is_not_saved_never_settles_at_display(monkeypatch):
    applied = _capture(monkeypatch)
    sid = "orw1240-draft"
    sm = _session(sid)
    _turn(sm, sid, "the shown scene", "k-1")
    # The next turn is mid-generation: its fold is staged but its reply is not saved (unanchored).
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
    keep = sm.keep_count_before_message(sid, row)
    sm.truncate_messages(sid, keep)
    assert fl.discard_pending_fold(OWNER, sid, keep) == 1
    _run(al._settle_pending_fold(OWNER, sid, at_display=True))
    assert applied == []
    # The re-told take folds normally (nothing of take one ever landed).
    _turn(sm, sid, "take two", "k-2")
    _run(_shown(sid))
    assert [a["content"] for a in applied] == ["take two"]


def test_try_again_after_the_fold_settled_never_folds_the_turn_twice(monkeypatch):
    applied = _capture(monkeypatch)
    sid = "orw1240-late-regen"
    sm = _session(sid)
    row = _turn(sm, sid, "take one (shown)", "k-1")
    _run(_shown(sid))
    assert len(applied) == 1
    # The player presses "Try again" after the window: the route truncates the shown row.
    keep = sm.keep_count_before_message(sid, row)
    sm.truncate_messages(sid, keep)
    fl.discard_pending_fold(OWNER, sid, keep)
    assert fl.is_superseded_settled(OWNER, sid)
    # The re-told take runs: the next-turn settle, then its belt stages, then its reply is saved.
    _run(al._settle_pending_fold(OWNER, sid))
    fl.stage_pending_fold(OWNER, sid, content="take two", with_ids=["npc:3"], kind="bonding",
                          consequence=None, felt_minutes=None, idempotency_key="k-2")
    assert fl.consume_staged_this_turn(OWNER, sid) is True, "the E22 guard still stands down for the re-told turn"
    assert not fl.has_pending_fold(OWNER, sid), "the re-told take stages no second fold"
    sm.add_message(sid, ChatMessage("assistant", "take two", metadata={}))
    assert fl.attach_row_anchor(OWNER, sid, "re-told-row") is False  # the re-told reply is saved; nothing was staged to anchor
    assert not fl.is_superseded_settled(OWNER, sid)
    assert al.schedule_settle_at_display(OWNER, sid) is None, "nothing staged, nothing scheduled"
    _run(al._settle_pending_fold(OWNER, sid))
    assert [a["content"] for a in applied] == ["take one (shown)"]
    # The next turn folds normally.
    _turn(sm, sid, "the next turn", "k-3")
    _run(_shown(sid))
    assert [a["content"] for a in applied] == ["take one (shown)", "the next turn"]


def test_a_truncate_of_an_older_row_after_the_next_message_behaves_as_before(monkeypatch):
    applied = _capture(monkeypatch)
    sid = "orw1240-older-edit"
    sm = _session(sid)
    row = _turn(sm, sid, "turn one", "k-1")
    _run(_shown(sid))
    _run(al._settle_pending_fold(OWNER, sid))  # the next message arrives: the window is over
    keep = sm.keep_count_before_message(sid, row)
    sm.truncate_messages(sid, keep)
    fl.discard_pending_fold(OWNER, sid, keep)
    assert not fl.is_superseded_settled(OWNER, sid)
    assert len(applied) == 1


def test_the_conversation_tether_survives_the_display_settle(monkeypatch):
    """ORW-1159: the next message tells the engine who was in the conversation; it used to read them off the staged fold."""
    _capture(monkeypatch)
    sid = "orw1240-tether"
    sm = _session(sid)
    _turn(sm, sid, "a talk", "k-1", ids=("npc:3", "npc:5"))
    _run(_shown(sid))
    assert not fl.has_pending_fold(OWNER, sid)
    assert fl.pending_fold_with_ids(OWNER, sid) == ["npc:3", "npc:5"]
    _run(al._settle_pending_fold(OWNER, sid))  # the next message's turn begins
    assert fl.pending_fold_with_ids(OWNER, sid) == []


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


def test_a_restart_between_the_settle_and_a_late_try_again_never_folds_the_turn_twice(monkeypatch, tmp_path):
    """The "already settled" mark is written with the ledger; the front end restarts (the ledger reloads from disk) and a late "Try again" still
    re-tells the turn without a second fold."""
    from src import belt_state_persist as bsp
    monkeypatch.setattr(bsp, "BELT_STATE_PATH", tmp_path / "belt.json")
    applied = _capture(monkeypatch)
    sid = "orw1240-restart"
    sm = _session(sid)
    row = _turn(sm, sid, "take one (shown)", "k-1")
    _run(_shown(sid))  # the display settle writes the ledger to disk itself
    assert len(applied) == 1 and bsp.BELT_STATE_PATH.exists()
    fl.clear_all()  # the restart: every in-memory store is gone
    assert bsp.restore() >= 1
    assert fl._LAST_SETTLED.get((OWNER, sid)) == row
    keep = sm.keep_count_before_message(sid, row)
    sm.truncate_messages(sid, keep)
    fl.discard_pending_fold(OWNER, sid, keep)
    bsp.save_now()  # the truncate route saves when the mark is set
    fl.clear_all()  # a second restart, after the truncate and before the re-told take
    bsp.restore()
    assert fl.is_superseded_settled(OWNER, sid)
    _run(al._settle_pending_fold(OWNER, sid))
    fl.stage_pending_fold(OWNER, sid, content="take two", with_ids=["npc:3"], kind="bonding",
                          consequence=None, felt_minutes=None, idempotency_key="k-2")
    assert not fl.has_pending_fold(OWNER, sid)
    _run(al._settle_pending_fold(OWNER, sid))
    assert [a["content"] for a in applied] == ["take one (shown)"]


def test_the_reply_waits_for_the_window_and_settles_at_once_when_the_player_leaves(monkeypatch):
    applied = _capture(monkeypatch)
    monkeypatch.setenv("ORWELL_SETTLE_AT_DISPLAY_DELAY_S", "60")
    sid = "orw1240-leave"
    sm = _session(sid)
    _turn(sm, sid, "the shown scene", "k-1")

    async def _go():
        waiting = al.schedule_settle_at_display(OWNER, sid)
        await asyncio.sleep(0.05)
        assert applied == [], "inside the window nothing has settled yet"
        assert await al.settle_at_display_now(OWNER, sid) is True
        await asyncio.sleep(0)
        assert waiting.cancelled(), "the waiting timer is replaced, never left to fire later"
        assert await al.settle_at_display_now(OWNER, sid) is False, "idempotent: nothing left"

    _run(_go())
    assert [a["content"] for a in applied] == ["the shown scene"]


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


def test_the_socket_close_and_the_chat_delete_settle_the_shown_reply():
    root = Path(__file__).resolve().parent.parent / "routes"
    ws = (root / "ws_routes.py").read_text()
    assert "settle_at_display_now(user, sock[\"canonical\"])" in ws
    sess = (root / "session_routes.py").read_text()
    pre = sess.index("_settle_shown_reply_before_delete(request, sid)  # ORW-1240")
    assert pre < sess.index("if session_manager.delete_session(sid):", pre), "settled while the row still exists"


def test_the_setting_turns_it_off(monkeypatch):
    from src.settings import settle_at_display_delay_s
    monkeypatch.delenv("ORWELL_FLAGS_OFF", raising=False)
    monkeypatch.delenv("ORWELL_SETTLE_AT_DISPLAY", raising=False)
    monkeypatch.delenv("ORWELL_SETTLE_AT_DISPLAY_DELAY_S", raising=False)
    assert settle_at_display_delay_s() == 60.0
    monkeypatch.setenv("ORWELL_SETTLE_AT_DISPLAY_DELAY_S", "nan")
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
    fl._SUPERSEDED_SETTLED.add((OWNER, "c"))
    fl._SETTLED_TETHER[(OWNER, "c")] = ["npc:3"]
    fl._SETTLED_TETHER[("other", "c")] = ["npc:4"]
    fl.forget_owner(OWNER)
    assert (OWNER, "c") not in fl._LAST_SETTLED and (OWNER, "c") not in fl._SUPERSEDED_SETTLED
    assert (OWNER, "c") not in fl._SETTLED_TETHER
    assert fl._SETTLED_TETHER[("other", "c")] == ["npc:4"], "another owner's state is never touched"


def test_the_route_schedules_the_settle_right_after_anchoring_the_reply():
    src = (Path(__file__).resolve().parent.parent / "routes" / "chat_routes.py").read_text()
    anchor = src.index("_fl.attach_row_anchor(ctx.user, session, _saved_id)")
    sched = src.index("schedule_settle_at_display(ctx.user, session)")
    assert 0 < sched - anchor < 1200

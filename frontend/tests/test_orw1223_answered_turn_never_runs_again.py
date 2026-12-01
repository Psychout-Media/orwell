"""ORW-1223: a message already sent and answered is never run again - after a reload, a reconnect, a restart or a chat switch.

Prod 12-01: a turn ran (and was answered) in one chat at 01:00Z while the window showed another; its browser outbox record was keyed to the
chat the WINDOW showed, so it was never released, and a reload at 01:30Z re-sent it. The server's dedupe (`_ADMITTED_TURNS`) is in-process and
forgets a turn when its run ends (and on every restart), so the repeat was stored in the second chat and answered again. Same shape on 11-28.

The server now treats a clientMsgId this user already stored as handled: answered (in any chat) or stored in ANOTHER chat -> the repeat is
acked `duplicate` + `finished` (with where the line and its reply live) and no run starts. A line stored in THIS chat with no reply yet (its run
died) keeps the B15 retry. Drives the REAL ws_routes.ws_session over the in-process fake socket and the test DB. Roles only."""
import asyncio
import importlib
import uuid

import pytest

from tests.support import ws_harness as H

ws_routes = importlib.import_module("routes.ws_routes")
ogs = importlib.import_module("src.orwell_game_session")
ti = importlib.import_module("src.turn_inflight")


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "false")
    monkeypatch.setenv("ORWELL_INFLIGHT_DIR", str(tmp_path))
    monkeypatch.setenv("ORWELL_RUN_DIR", str(tmp_path))
    monkeypatch.setattr(ogs, "GAME_SESSION_PATH", tmp_path / "orwell_game_session.json")
    monkeypatch.setattr(ws_routes, "_is_live", lambda sid: True)

    async def _state(user):
        return {"started": True, "beatSeq": 10}
    monkeypatch.setattr(ws_routes, "_engine_state", _state)
    for m in (ti._admitting, ti._expired, ti._pinned):
        m.clear()
    ws_routes._ADMITTED_TURNS.clear()   # a restart: the in-process memory of earlier runs is gone
    H.reset_runs()
    yield
    H.reset_runs()
    ws_routes.set_turn_stream_factory(None)
    ws_routes._ADMITTED_TURNS.clear()
    for m in (ti._admitting, ti._expired, ti._pinned):
        m.clear()


def _seed(session_id, owner, rows):
    """rows: [(seq, role, client_msg_id)]"""
    from core.database import SessionLocal, Session as DBSession, ChatMessage as DBMsg
    db = SessionLocal()
    try:
        db.add(DBSession(id=session_id, name="t", model="m", endpoint_url="u", owner=owner))
        db.flush()
        for seq, role, cmid in rows:
            db.add(DBMsg(id=f"{session_id}-{seq}", session_id=session_id, role=role, content="line", seq=seq, client_msg_id=cmid))
        db.commit()
    finally:
        db.close()


def _drive(run, canonical, client_msg_id):
    """Send one turn on a socket bound to `canonical`; return (the ack's d, the clientMsgIds the run factory was asked to run)."""
    ran = []

    def _factory(d, canon, user):
        ran.append((d.get("clientMsgId"), canon))

        async def _agen():
            yield H.sse_done()
        return _agen()

    ws_routes.set_turn_stream_factory(_factory)
    out = {}

    async def main():
        H.seed_live_game(None, canonical)
        ws = H.new_ws(); t = H.spawn(ws)
        await H.hello(ws, canonical)
        ws.client_send({"t": "turn", "ch": "chat", "cid": "t1", "d": {"message": "again", "clientMsgId": client_msg_id, "expectedBeatSeq": 10}})
        f = await ws.recv_where(lambda f: f.get("cid") == "t1")
        out["d"] = f.get("d") or {}
        out["t"] = f.get("t")
        for _ in range(20):
            await asyncio.sleep(0)
        await H.stop(ws, t)
        await H.aclose_runs()

    run(main())
    return out, ran


def _ids():
    u = uuid.uuid4().hex[:8]
    return f"chat-a-{u}", f"chat-b-{u}", f"c-1796086807964-{u}"


def test_an_answered_turn_resent_into_another_chat_after_a_restart_is_acked_and_never_runs(run):
    """The prod shape: stored + answered in chat A, re-sent 30 min and a restart later on a socket bound to chat B."""
    a, b, cmid = _ids()
    _seed(a, None, [(0, "user", cmid), (1, "assistant", None)])
    _seed(b, None, [(0, "user", "c-other"), (1, "assistant", None)])
    out, ran = _drive(run, b, cmid)
    assert ran == [], f"a message already answered must never start a run again: {ran}"
    d = out["d"]
    assert out["t"] == "ack" and d.get("accepted") is True and d.get("duplicate") is True and d.get("finished") is True, out
    assert d.get("sessionId") == a and d.get("seq") == 0, f"the ack says where the line lives: {d}"
    assert (d.get("reply") or {}).get("seq") == 1, f"and the reply that answered it: {d}"


def test_an_answered_turn_resent_into_the_same_chat_after_a_restart_never_runs(run):
    a, _b, cmid = _ids()
    _seed(a, None, [(0, "user", cmid), (1, "assistant", None)])
    out, ran = _drive(run, a, cmid)
    assert ran == [] and out["d"].get("duplicate") is True and out["d"].get("finished") is True, (out, ran)


def test_a_line_stored_in_another_chat_without_a_reply_is_not_run_a_second_time(run):
    a, b, cmid = _ids()
    _seed(a, None, [(0, "user", cmid)])
    _seed(b, None, [])
    out, ran = _drive(run, b, cmid)
    assert ran == [] and out["d"].get("sessionId") == a, (out, ran)


def test_the_b15_retry_still_runs_a_stored_but_unanswered_line_in_its_own_chat(run):
    """Its run died with the process (the line is stored, no reply): the same-chat retry runs again and adopts the recorded line (B15)."""
    a, _b, cmid = _ids()
    _seed(a, None, [(0, "user", cmid)])
    out, ran = _drive(run, a, cmid)
    assert ran == [(cmid, a)], (out, ran)
    assert out["d"].get("accepted") is True and not out["d"].get("duplicate"), out


def test_a_new_client_msg_id_runs(run):
    a, _b, cmid = _ids()
    _seed(a, None, [(0, "user", "c-earlier"), (1, "assistant", None)])
    out, ran = _drive(run, a, cmid)
    assert ran == [(cmid, a)] and not out["d"].get("duplicate"), (out, ran)


def test_the_lookup_is_per_owner(monkeypatch):
    """Auth on: another player's line with the same id is not this player's."""
    monkeypatch.setattr(ws_routes, "_auth_disabled", lambda: False)
    a, b, cmid = _ids()
    _seed(a, "player-one", [(0, "user", cmid), (1, "assistant", None)])
    assert ws_routes._persisted_turn("player-two", cmid) is None
    got = ws_routes._persisted_turn("player-one", cmid)
    assert got and got["sessionId"] == a and got["reply"]["seq"] == 1, got

"""ORW-1222 follow-up to the merged hold: a message sent while the house is still being written is kept by the SERVER-side run (not the
socket). If the page reloads (socket drops) during the hold, the message plays exactly once when the hold lifts, and a re-send of the same
clientMsgId after the reconnect never plays it a second time. Roles only."""
import asyncio
import importlib

import pytest

from tests.support import ws_harness as H

ws_routes = importlib.import_module("routes.ws_routes")
chat_routes = importlib.import_module("routes.chat_routes")
ogs = importlib.import_module("src.orwell_game_session")
ti = importlib.import_module("src.turn_inflight")
authoring = importlib.import_module("src.orwell_cast_authoring")


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "false")
    monkeypatch.setenv("ORWELL_INFLIGHT_DIR", str(tmp_path))
    monkeypatch.setenv("ORWELL_RUN_DIR", str(tmp_path))
    monkeypatch.setattr(ogs, "GAME_SESSION_PATH", tmp_path / "orwell_game_session.json")
    monkeypatch.setattr(ws_routes, "_is_live", lambda sid: True)
    monkeypatch.setattr(chat_routes, "_HOUSE_HOLD_POLL_S", 0.01)

    async def _state(user):
        return {"started": True, "beatSeq": 10}
    monkeypatch.setattr(ws_routes, "_engine_state", _state)
    for m in (ti._admitting, ti._expired, ti._pinned):
        m.clear()
    ti._registry_size = 0
    authoring._HOUSE_ENTRY_GATE_BLOCKS.clear()
    H.reset_runs()
    yield
    authoring._HOUSE_ENTRY_GATE_BLOCKS.clear()
    H.reset_runs()
    ws_routes.set_turn_stream_factory(None)
    for m in (ti._admitting, ti._expired, ti._pinned):
        m.clear()


def test_a_message_sent_in_the_hold_plays_once_after_a_reload(run):
    played = []

    async def _prepare(request):
        played.append("m-1")

        async def _stream():
            await gate.wait()
            yield "data: narration\n\n"
            yield H.sse_done()
        return chat_routes._PreparedChatTurn(_stream, "s1", None, False)

    ws_routes.set_turn_stream_factory(chat_routes.make_ws_turn_stream_factory(_prepare))

    async def main():
        nonlocal gate
        gate = asyncio.Event()
        canon = H.seed_live_game(None, "live-canon")
        ws = H.new_ws(); t = H.spawn(ws)
        await H.hello(ws, canon)
        authoring.begin_house_entry_hold(None, {"authored": 2, "total": 15})
        ws.client_send({"t": "turn", "ch": "chat", "cid": "c1", "d": {"message": "hi", "clientMsgId": "m-1", "expectedBeatSeq": 10}})
        ack = await ws.recv_where(lambda f: f.get("cid") == "c1" and f.get("t") in ("error", "ack"))
        assert ack["t"] == "ack" and ack["d"]["accepted"] is True, ack
        assert played == [], "held: nothing played while the hold is up"
        ws.client_disconnect()  # the page reloads during the hold
        await H.stop(ws, t)
        await asyncio.sleep(0.05)
        assert played == [], "the socket dropping does not play or drop the held turn"
        authoring.clear_house_entry_gate_block(None)  # the hold lifts
        for _ in range(100):
            if played:
                break
            await asyncio.sleep(0.02)
        assert len(played) == 1, "the held message plays when the hold lifts, though the socket is gone"
        ws2 = H.new_ws(); t2 = H.spawn(ws2)
        await H.hello(ws2, canon)
        ws2.client_send({"t": "turn", "ch": "chat", "cid": "c2", "d": {"message": "hi", "clientMsgId": "m-1", "expectedBeatSeq": 10}})  # re-send after reconnect
        ack2 = await ws2.recv_where(lambda f: f.get("cid") == "c2" and f.get("t") in ("error", "ack"))
        assert ack2["t"] == "ack" and ack2["d"].get("duplicate") is True, ack2
        await asyncio.sleep(0.05)
        assert len(played) == 1, "the re-send is acked as a duplicate, never played twice"
        gate.set()
        await H.stop(ws2, t2)
        await H.aclose_runs()

    gate = None
    run(main())

"""ORW-1222: while the house-entry hold is on (the cast is still being written) a typed turn is REFUSED at admission with the retryable `update-holding` (the client keeps the
message and re-sends it), and nothing reaches the narrator. When the hold lifts the same message is admitted. Roles only."""
import importlib

import pytest

from tests.support import ws_harness as H

ws_routes = importlib.import_module("routes.ws_routes")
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


def test_a_turn_during_the_hold_is_refused_unplayed_and_admitted_once_it_lifts(run):
    started = []

    def _factory(d, canonical, user):
        started.append(d.get("clientMsgId"))

        async def _agen():
            yield H.sse_done()
        return _agen()

    ws_routes.set_turn_stream_factory(_factory)

    async def main():
        canon = H.seed_live_game(None, "live-canon")
        ws = H.new_ws(); t = H.spawn(ws)
        await H.hello(ws, canon)
        authoring.begin_house_entry_hold(None)
        ws.client_send({"t": "turn", "ch": "chat", "cid": "c1", "d": {"message": "hi", "clientMsgId": "m-1", "expectedBeatSeq": 10}})
        err = await ws.recv_where(lambda f: f.get("cid") == "c1" and f.get("t") in ("error", "ack"))
        assert err["t"] == "error" and err["d"]["code"] == "update-holding", err
        assert err["d"]["retryAfterMs"] > 0 and err["d"]["untilMs"] > 0
        assert started == [], "nothing reaches the narrator during the hold"
        assert not ti._admitting, "a refused turn is not counted in flight"
        authoring.clear_house_entry_gate_block(None)
        ws.client_send({"t": "turn", "ch": "chat", "cid": "c2", "d": {"message": "hi", "clientMsgId": "m-1", "expectedBeatSeq": 10}})
        ack = await ws.recv_where(lambda f: f.get("cid") == "c2" and f.get("t") in ("error", "ack"))
        assert ack["t"] == "ack" and ack["d"]["accepted"] is True, ack
        await H.stop(ws, t)
        await H.aclose_runs()

    run(main())

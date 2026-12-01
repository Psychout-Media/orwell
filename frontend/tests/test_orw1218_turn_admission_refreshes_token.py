"""ORW-1218: a chat turn admitted with a page token that is behind the engine (casting write-backs moved the beat with no edge to the page) is answered, and the admission's
own fresh read of the engine beat now also refreshes the FE's server-side compare-and-swap token, so the turn's first engine write does not carry the pre-casting number and
draw a `stale-beat` 409. A `decision` frame with a genuinely stale token is still refused. Roles only."""
import importlib

import pytest

from tests.support import ws_harness as H

ws_routes = importlib.import_module("routes.ws_routes")
ogs = importlib.import_module("src.orwell_game_session")
chat_helpers = importlib.import_module("routes.chat_helpers")


@pytest.fixture(autouse=True)
def _ws_env(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "false")
    monkeypatch.setattr(ogs, "GAME_SESSION_PATH", tmp_path / "orwell_game_session.json")
    monkeypatch.setattr(ws_routes, "_is_live", lambda sid: True)
    monkeypatch.setattr(ws_routes, "_engine_state", _state_at(30))
    H.reset_runs()
    chat_helpers._LAST_BEAT_SEQ.clear()
    yield
    chat_helpers._LAST_BEAT_SEQ.clear()
    H.reset_runs()
    ws_routes.set_turn_stream_factory(None)


def _state_at(cur):
    async def _state(user):
        return {"started": True, "beatSeq": cur}
    return _state


def test_first_turn_after_casting_refreshes_the_fe_token(run):
    seen = {}

    def _factory(d, canonical, user):
        seen["token_at_run_start"] = chat_helpers.last_beat_seq(user)
        async def _agen():
            yield H.sse_done()
        return _agen()

    ws_routes.set_turn_stream_factory(_factory)

    async def main():
        canon = H.seed_live_game(None, "live-canon")
        chat_helpers._LAST_BEAT_SEQ[chat_helpers._beat_seq_key(None)] = 4  # the token from before casting finished
        ws = H.new_ws(); t = H.spawn(ws)
        await H.hello(ws, canon)
        ws.client_send({"t": "turn", "ch": "chat", "cid": "c_turn",
                        "d": {"message": "I say hello", "expectedBeatSeq": 4}})
        ack = await ws.recv_where(lambda f: f.get("cid") == "c_turn")
        assert ack["t"] == "ack" and ack["d"]["accepted"] is True, ack
        assert seen["token_at_run_start"] == 30
        await H.stop(ws, t)

    run(main())

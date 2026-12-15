"""ORW-1653 - the history handler the APP serves honours the delta cursors AND keeps the R-VLT-2 scrub.

`/api/history/{id}` used to be registered twice (session_routes first, history_routes second); the first match won and it
ignored `after_seq` / `before_seq` / `limit`, so every web "delta" re-sent the whole transcript, with no top-level id/seq.
These go through the app's real router order. Roles only: no names.
"""
import importlib
import uuid

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from core.models import ChatMessage
from routes import chat_helpers

session_routes = importlib.import_module("routes.session_routes")
history_routes = importlib.import_module("routes.history_routes")
ogs = importlib.import_module("src.orwell_game_session")

_SECRET = "the nominee privately told production they will flip on the HOH"
_OWNER = "orw1653-player"


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(ogs, "GAME_SESSION_PATH", tmp_path / "orwell_game_session.json")
    monkeypatch.delenv("ORWELL_GAME_BUILD", raising=False)
    monkeypatch.delenv("BBAI_GAME_BUILD", raising=False)
    monkeypatch.setattr(session_routes, "router", APIRouter(prefix="/api", tags=["sessions"]))


@pytest.fixture
def served():
    from core.session_manager import SessionManager
    from core.models import set_session_manager
    import core.models as core_models
    manager = SessionManager()
    prior = getattr(core_models, "_session_manager", None)
    set_session_manager(manager)
    sid = f"orw1653-{uuid.uuid4().hex[:10]}"
    manager.create_session(sid, "Season 1", "http://x", "the-model", owner=_OWNER)
    sess = manager.get_session(sid)
    for i in range(3):
        sess.add_message(ChatMessage("user", f"player line {i}", metadata={}))
        chat_helpers.save_assistant_response(
            sess, manager, sid, '<think time="1.0">' + _SECRET + f"</think>Narration {i}.",
            {"model": "the-model"}, game=True)
    app = FastAPI()

    @app.middleware("http")
    async def _signed_in(request, call_next):
        request.state.current_user = _OWNER
        return await call_next(request)

    # the app's order (app.py): session routes first, then the history routes
    app.include_router(session_routes.setup_session_routes(manager, {"REQUEST_TIMEOUT": 2}))
    app.include_router(history_routes.setup_history_routes(manager))
    yield TestClient(app), sid
    set_session_manager(prior)


def _get(served, **params):
    client, sid = served
    res = client.get(f"/api/history/{sid}", params=params)
    assert res.status_code == 200
    return res.json(), res.text


def test_no_params_is_the_whole_scrubbed_transcript_with_id_and_seq(served):
    body, raw = _get(served)
    rows = body["history"]
    assert len(rows) == 6 and "page" not in body
    assert _SECRET not in raw and "<think" not in raw
    assert all(isinstance(r.get("id"), str) and isinstance(r.get("seq"), int) for r in rows)
    assert [r["seq"] for r in rows] == sorted(r["seq"] for r in rows)


def test_after_seq_returns_only_the_newer_rows(served):
    whole, _ = _get(served)
    cut = whole["history"][2]["seq"]
    body, raw = _get(served, after_seq=cut)
    assert [r["seq"] for r in body["history"]] == [r["seq"] for r in whole["history"] if r["seq"] > cut]
    assert len(body["history"]) == 3 and body["page"]["total"] == 6
    assert all("id" in r for r in body["history"])
    assert _SECRET not in raw


def test_before_seq_and_limit_page_backwards(served):
    whole, _ = _get(served)
    seqs = [r["seq"] for r in whole["history"]]
    body, raw = _get(served, before_seq=seqs[4], limit=2)
    assert [r["seq"] for r in body["history"]] == seqs[2:4]
    assert body["page"]["hasMore"] is True
    tail, raw2 = _get(served, limit=2)
    assert [r["seq"] for r in tail["history"]] == seqs[4:]
    assert _SECRET not in raw and _SECRET not in raw2


def test_a_player_gets_neither_model_nor_endpoint_url_but_an_admin_does(served, monkeypatch):
    """The game build withholds infrastructure details from a non-admin; an admin keeps them."""
    import src.tool_security as tool_security
    monkeypatch.setattr(tool_security, "owner_is_admin_or_single_user", lambda owner: False)
    player, raw = _get(served)
    assert "model" not in player and "endpoint_url" not in player
    assert "http://x" not in raw  # per-row metadata still carries the message's own model tag (pre-existing, not the response-level key)
    paged, raw2 = _get(served, after_seq=0)
    assert "model" not in paged and "endpoint_url" not in paged and "http://x" not in raw2
    monkeypatch.setattr(tool_security, "owner_is_admin_or_single_user", lambda owner: True)
    admin, _ = _get(served)
    assert admin["model"] == "the-model" and admin["endpoint_url"] == "http://x"


def test_the_converged_probe_never_skips_a_bubble_still_streaming():
    """The legacy reconcile's `?limit=1` probe is live again once the paged handler is served: its 'converged' shortcut must not skip the adopt pass that finalizes a just-streamed bubble."""
    from pathlib import Path
    js = (Path(__file__).resolve().parent.parent / "static" / "js" / "chatReconcile.js").read_text()
    probe = js[js.index("async function _convergedProbe"):js.index("export async function softReloadHistory")] if "async function _convergedProbe" in js else js
    assert "querySelector('.msg.streaming')" in probe

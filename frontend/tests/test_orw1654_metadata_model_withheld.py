"""ORW-1654 - a player's history rows carry no per-message `model` / `requested_model` tag (game build); an admin's do; storage keeps them.

Through the app's real router order (as in test_orw1653). Roles only: no names.
"""
import importlib
import uuid

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from core.models import ChatMessage, public_metadata, viewer_metadata
from routes import chat_helpers

session_routes = importlib.import_module("routes.session_routes")
history_routes = importlib.import_module("routes.history_routes")
ogs = importlib.import_module("src.orwell_game_session")

_OWNER = "orw1654-player"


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
    sid = f"orw1654-{uuid.uuid4().hex[:10]}"
    manager.create_session(sid, "Season 1", "http://x", "the-model", owner=_OWNER)
    sess = manager.get_session(sid)
    for i in range(3):
        sess.add_message(ChatMessage("user", f"player line {i}", metadata={}))
        chat_helpers.save_assistant_response(
            sess, manager, sid, f"Narration {i}.",
            {"model": "the-model", "requested_model": "the-requested-model"}, game=True)
    app = FastAPI()

    @app.middleware("http")
    async def _signed_in(request, call_next):
        request.state.current_user = _OWNER
        return await call_next(request)

    app.include_router(session_routes.setup_session_routes(manager, {"REQUEST_TIMEOUT": 2}))
    app.include_router(history_routes.setup_history_routes(manager))
    yield TestClient(app), sid, sess
    set_session_manager(prior)


def _rows(served, **params):
    client, sid, _ = served
    res = client.get(f"/api/history/{sid}", params=params)
    assert res.status_code == 200
    return res.json()["history"], res.text


def _as(monkeypatch, admin):
    import src.tool_security as tool_security
    monkeypatch.setattr(tool_security, "owner_is_admin_or_single_user", lambda owner: admin)


def test_a_player_rows_carry_neither_model_tag_whole_or_paged(served, monkeypatch):
    _as(monkeypatch, False)
    for params in ({}, {"after_seq": 0}, {"limit": 2}):
        rows, raw = _rows(served, **params)
        assert rows
        for r in rows:
            md = r.get("metadata") or {}
            assert "model" not in md and "requested_model" not in md
        assert "the-model" not in raw and "the-requested-model" not in raw


def test_an_admin_rows_keep_both_tags(served, monkeypatch):
    _as(monkeypatch, True)
    rows, _ = _rows(served)
    tagged = [r for r in rows if (r.get("metadata") or {}).get("model")]
    assert tagged and all(r["metadata"]["requested_model"] == "the-requested-model" for r in tagged)


def test_the_non_game_build_keeps_them_for_everyone(served, monkeypatch):
    _as(monkeypatch, False)
    monkeypatch.setenv("ORWELL_GAME_BUILD", "0")
    rows, _ = _rows(served)
    assert any((r.get("metadata") or {}).get("model") for r in rows)


def test_storage_still_holds_the_tags(served, monkeypatch):
    _as(monkeypatch, False)
    _rows(served)
    _, _, sess = served
    assert any((m.metadata or {}).get("model") == "the-model" for m in sess.history)


def test_viewer_metadata_keeps_the_admin_stripping_and_never_mutates():
    md = {"model": "m", "requested_model": "r", "admin_engine_results": [1], "other": 1}
    out = viewer_metadata(md, admin=False)
    assert out == {"other": 1}
    assert viewer_metadata(md, admin=True) == public_metadata(md) and "model" in viewer_metadata(md, admin=True)
    assert md["model"] == "m" and "admin_engine_results" in md
    assert viewer_metadata(None, admin=False) is None

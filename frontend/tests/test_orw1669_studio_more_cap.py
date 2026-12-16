"""ORW-1669: "Generate 3 more" in the headshot studio is capped per account per season (5 batches on top of the first 3),
and an admin is exempt. Through the real route; the image generator is faked. Roles only."""
import importlib
import io

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

op = importlib.import_module("src.orwell_portraits")
orwell_routes = importlib.import_module("routes.orwell_routes")
ledger = importlib.import_module("src.orwell_warm_ledger")


def _img():
    b = io.BytesIO(); Image.new("RGB", (64, 64), (70, 90, 110)).save(b, "PNG"); return b.getvalue()


class _Auth:
    is_configured = True

    def __init__(self, admin): self._admin = admin
    def is_admin(self, u): return self._admin


def _client(monkeypatch, tmp_path, admin=None):
    for k, v in (("PORTRAITS_DIR", "portraits"), ("AVATARS_DIR", "avatars"), ("HEADSHOTS_DIR", "headshots"), ("PORTRAIT_LOG_PATH", "log.jsonl")):
        monkeypatch.setattr(op, k, tmp_path / v)
    monkeypatch.setattr(ledger, "LEDGER_PATH", tmp_path / "ledger.json")
    monkeypatch.setattr(op, "image_generation_available", lambda u: True)
    monkeypatch.setattr(op, "_photo_season", lambda u: "season-a")
    calls = []

    async def gen(prompt, user, reference_png=None):
        calls.append(1)
        return b"\x89PNG-x"
    monkeypatch.setattr(op, "_generate_one", gen)
    monkeypatch.setenv("AUTH_ENABLED", "false")
    app = FastAPI(); app.include_router(orwell_routes.setup_orwell_routes())
    if admin is not None:
        app.state.auth_manager = _Auth(admin)
        monkeypatch.setenv("AUTH_ENABLED", "true")
        monkeypatch.setattr(orwell_routes, "_current_user", lambda request: "someone")
    c = TestClient(app, raise_server_exceptions=False)
    op.save_player_intake("someone" if admin is not None else "default", _img(), "reference")
    return c, calls


def _more(c, seen):
    return c.post(f"/api/orwell/portrait/studio/generate?more=1&seen={seen}&rid=r{seen}").json()


def test_the_sixth_more_is_refused_with_the_plain_line_and_buys_nothing(tmp_path, monkeypatch):
    c, calls = _client(monkeypatch, tmp_path)
    first = c.post("/api/orwell/portrait/studio/generate").json()
    assert first["generated"] == 3 and first["moreLeft"] == 5
    n = 3
    for i in range(5):
        d = _more(c, n); n = d["generated"]
    assert n == 18 and len(calls) == 18 and d["moreLeft"] == 0
    refused = _more(c, n)
    assert refused["reason"] == "That's the last batch for this season; pick your favourite"
    assert len(calls) == 18 and refused["generated"] == 18
    assert c.get("/api/orwell/portrait/intake").json()["moreLeft"] == 0


def test_a_new_season_starts_the_count_again(tmp_path, monkeypatch):
    c, calls = _client(monkeypatch, tmp_path)
    c.post("/api/orwell/portrait/studio/generate")
    n = 3
    for _ in range(5):
        n = _more(c, n)["generated"]
    monkeypatch.setattr(op, "_photo_season", lambda u: "season-b")
    assert c.get("/api/orwell/portrait/intake").json()["moreLeft"] == 5


def test_an_admin_is_exempt(tmp_path, monkeypatch):
    c, calls = _client(monkeypatch, tmp_path, admin=True)
    c.post("/api/orwell/portrait/studio/generate")
    n = 3
    for _ in range(6):
        d = _more(c, n); n = d["generated"]
    assert n == 21 and len(calls) == 21

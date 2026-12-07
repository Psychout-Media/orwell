"""ORW-751 (0208 rule 1): the new-season screen carries the player's own choice. The /next-season route passes `returnAs` (a season number of one of the player's own previous characters)
and `start` through to createCharacter; the browser state projection carries `ownCharacters` (name + season number, nothing else); the panel lists the earlier characters. Roles only."""
import importlib
import pathlib

from fastapi import FastAPI
from fastapi.testclient import TestClient

orwell_engine = importlib.import_module("src.orwell_engine")
orwell_routes = importlib.import_module("routes.orwell_routes")
orwell_seasons = importlib.import_module("src.orwell_seasons")
JS = (pathlib.Path(__file__).resolve().parent.parent / "static" / "js" / "orwellNewSeason.js").read_text()


def _post(tmp_path, monkeypatch, body):
    monkeypatch.setattr(orwell_seasons, "SEASONS_PATH", tmp_path / "s.json")

    async def fake_state(user=None):
        return {"started": True, "finished": True}

    seen = {}

    async def fake_create(name, **kwargs):
        seen.update(kwargs)
        return {"started": True}

    monkeypatch.setattr(orwell_engine, "get_game_state", fake_state)
    monkeypatch.setattr(orwell_engine, "create_character", fake_create)
    monkeypatch.setattr(importlib.import_module("src.orwell_portraits"), "scrub_user", lambda u: None)
    app = FastAPI()
    app.include_router(orwell_routes.setup_orwell_routes())
    r = TestClient(app, raise_server_exceptions=False).post("/api/orwell/next-season", json=body)
    assert r.status_code == 200, r.text
    return seen


def test_return_as_an_earlier_character_is_passed_through_and_is_not_a_plain_keep(tmp_path, monkeypatch):
    seen = _post(tmp_path, monkeypatch, {"keep": True, "confirm": True, "returnAs": 2})
    assert seen["return_as"] == 2 and seen["confirm_restart"] is True
    assert seen["keep_character"] is False  # the named character is restored by the engine; the plain "same person" carry is not stacked on it


def test_a_plain_keep_is_unchanged(tmp_path, monkeypatch):
    seen = _post(tmp_path, monkeypatch, {"keep": True, "confirm": True})
    assert seen["keep_character"] is True and seen["return_as"] is None and seen["start"] is None


def test_start_passes_only_the_two_values_the_engine_accepts(tmp_path, monkeypatch):
    assert _post(tmp_path, monkeypatch, {"keep": True, "confirm": True, "start": "return"})["start"] == "return"
    assert _post(tmp_path, monkeypatch, {"keep": True, "confirm": True, "start": "anything"})["start"] is None


def test_the_browser_state_projection_keeps_own_characters_name_and_season_only():
    st = {"started": True, "finished": True, "ownCharacters": [{"season": 1, "name": "A", "fields": {"secret": 1}, "hidden": "x"}, {"season": 2, "name": "B"}]}
    out = orwell_routes._project_for_browser(st, orwell_routes._BROWSER_STATE_SHAPE)
    assert out["ownCharacters"] == [{"season": 1, "name": "A"}, {"season": 2, "name": "B"}]


def test_the_panel_lists_earlier_characters_and_posts_the_season_number():
    assert "ownCharacters" in JS and "slice(0, -1)" in JS      # the newest is "Keep this houseguest" already
    assert "returnAs: _lastReturnAs" in JS and '"/api/orwell/next-season"' in JS

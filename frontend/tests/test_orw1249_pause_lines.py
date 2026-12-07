"""ORW-1249: every pause line of the one check is counted in the admin health view, with an alarm above 2 percent of turns; and `game_one_check: false` switches the check off with no restart.
Stubbed narrator, judge and engine."""
import json

import pytest

import src.agent_tools  # noqa: F401  (import order: agent_tools before routes.chat_helpers)
from routes import admin_health_routes as health
from src import orwell_sync_ledger as led
from src import settings
from test_one_check_wired import _clean, _run, _rw  # noqa: F401  (the registry reset fixture rides along)
from test_orw408_sentence_rewrite import CLEAN_A, TAIL
from test_orw1249_go_live_loop import FIXED, WRONG, _judge

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off")]


def _rows(turns: int, paused: int) -> list:
    return [{"counters": {"one-check-pause": 1} if i < paused else {}} for i in range(turns)]


def _alarms(section) -> list:
    return [a for a in health._compute_alarms({}, pause_lines=section) if a["code"] == "one-check-pause"]


@pytest.mark.parametrize("turns,paused,alert", [(100, 0, False), (100, 2, False), (100, 3, True), (49, 49, False), (50, 2, True)])
def test_the_alarm_fires_only_above_two_percent_of_a_big_enough_sample(turns, paused, alert):
    section = led.pause_lines(_rows(turns, paused))
    assert (section["turns"], section["paused"], section["alert"]) == (turns, paused, alert)
    assert bool(_alarms(section)) is alert


def test_the_alarm_and_the_health_section_read_the_users_ledger():
    for i in range(60):
        if i < 5:
            led.note_counter("pause-user", led.PAUSE_LINE_COUNTER)
        led.record_unledgered_turn("pause-user", session="s", reason="no-record")
    assert health._pause_lines_section("pause-user")["paused"] == 5
    assert health._pause_lines_section("someone-else")["paused"] == 0
    (alarm,) = _alarms(health._pause_lines_section("pause-user"))
    assert alarm["count"] == 5 and "game_one_check" in alarm["detail"]


def test_a_turn_with_an_unreadable_state_is_counted(monkeypatch):
    from src import one_check

    async def unreadable(owner):
        raise RuntimeError("engine away")
    monkeypatch.setattr(one_check, "_default_reader", unreadable)
    shown, _, _ = _run(monkeypatch, [{"deltas": [CLEAN_A, TAIL]}], owner="pause-unreadable")
    assert CLEAN_A.strip() not in shown
    assert led.get_pause_lines("pause-unreadable")["paused"] == 1


def test_a_turn_whose_check_raises_is_counted(monkeypatch):
    from src import one_check_turn

    async def boom(*a, **kw):
        raise RuntimeError("check broke")
    monkeypatch.setattr(one_check_turn, "check_turn", boom)
    shown, _, _ = _run(monkeypatch, [{"deltas": [CLEAN_A, TAIL]}], owner="pause-raised")
    assert CLEAN_A.strip() not in shown
    assert led.get_pause_lines("pause-raised")["paused"] == 1


@pytest.fixture
def settings_file(monkeypatch, tmp_path):
    path = tmp_path / "settings.json"
    monkeypatch.setattr(settings, "SETTINGS_FILE", str(path))
    settings._invalidate_caches()
    yield path
    settings._invalidate_caches()


def _admin_post(body: dict) -> dict:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from routes.auth_routes import setup_auth_routes

    class Admin:
        def get_username_for_token(self, token):
            return "operator"

        def is_admin(self, user):
            return True
    app = FastAPI()
    app.include_router(setup_auth_routes(Admin()))
    r = TestClient(app).post("/api/auth/settings", json=body)
    assert r.status_code == 200
    return r.json()


def test_game_one_check_false_switches_the_check_off_with_no_restart(monkeypatch, caplog, settings_file):
    import logging
    caplog.set_level(logging.INFO)
    settings_file.write_text("{}", encoding="utf-8")
    assert settings.get_setting("game_one_check") is True
    sent = _judge(monkeypatch)
    calls = _rw(monkeypatch, FIXED)
    shown, _, _ = _run(monkeypatch, [{"deltas": [CLEAN_A, WRONG, TAIL]}], owner="switch-on")
    assert shown.strip() == FIXED and len(calls) == 1
    # the switch, through the admin route, in the same running process
    assert _admin_post({"game_one_check": False})["game_one_check"] is False
    sent.clear(), calls.clear(), caplog.clear()
    shown, _, _ = _run(monkeypatch, [{"deltas": [CLEAN_A, WRONG, TAIL]}], owner="switch-off")
    assert shown.strip() == (CLEAN_A + WRONG + TAIL).strip()
    assert sent == [] and calls == [] and not [r for r in caplog.records if r.getMessage().startswith("[one-check]")]


@pytest.mark.parametrize("start", [{}, {"game_one_check": False, "game_one_check_judge": False}])
def test_a_false_edited_into_the_file_after_the_first_load_stands(settings_file, start):
    settings_file.write_text(json.dumps(start), encoding="utf-8")
    assert settings.get_setting("game_one_check") is True
    saved = json.loads(settings_file.read_text(encoding="utf-8"))
    assert saved["game_one_check_golive"] is True
    settings_file.write_text(json.dumps({**saved, "game_one_check": False}), encoding="utf-8")
    settings._invalidate_caches()
    assert settings.get_setting("game_one_check") is False

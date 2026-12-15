"""ORW-1618 (settings side of ORW-1253): restoring a settings backup drops a one-time migration's marker only when the backup itself supplies a value that migration controls.

#4326 dropped both markers whenever the backup did not carry them. An import of unrelated settings (only a model name) therefore removed the go-live marker, and on the next load
the go-live migration dropped the box's saved `game_one_check: false`, the documented rollback. That turned the one check back on. A backup that carries only one of the two
markers left the state mixed in the same way. Driven through the real `POST /api/import` route with auth off. Roles only (no game content)."""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src import settings as st

_V = st.DEFAULT_SETTINGS["game_one_check_go_live_rules_version"]
_OLD_DEFAULT = ["fact-judge", "scene-breaker"]


class _Nothing:
    def load_all(self):
        return []

    def get_all(self):
        return {}

    def save(self, *_a, **_k):
        pass


@pytest.fixture
def box(tmp_path, monkeypatch):
    """A settings file on disk and a client for the real import route. Returns (client, write(saved), load())."""
    from routes.backup_routes import setup_backup_routes
    monkeypatch.setenv("AUTH_ENABLED", "false")
    path = tmp_path / "settings.json"
    monkeypatch.setattr(st, "SETTINGS_FILE", str(path))
    app = FastAPI()
    app.include_router(setup_backup_routes(_Nothing(), _Nothing(), _Nothing()))

    def write(saved):
        path.write_text(json.dumps(saved))
        st._invalidate_caches()

    def load():
        st._invalidate_caches()
        return st.load_settings()
    yield TestClient(app), write, load
    st._invalidate_caches()   # the settings read from this file must not outlive the test (a 2 s cache)


def _restore(client, settings):
    r = client.post("/api/import", json={"settings": settings})
    assert r.status_code == 200, r.text
    st._invalidate_caches()


# ── failing on #4338's head: an import that does not touch what a migration controls undid the rollback ──

def test_importing_unrelated_settings_keeps_the_one_check_rollback(box):
    client, write, load = box
    write({"game_one_check_golive": True, "game_one_check": False, "game_one_check_go_live_rules_version": _V})   # the admin rolled the one check back after go-live
    assert load()["game_one_check"] is False
    _restore(client, {"default_model": "probe"})
    got = load()
    assert got["default_model"] == "probe"
    assert got["game_one_check"] is False, "an unrelated import turned the one check back on"


def test_importing_unrelated_settings_keeps_a_rules_list_the_admin_chose(box):
    client, write, load = box
    write({"game_one_check_golive": True, "game_one_check_go_live_rules": _OLD_DEFAULT, "game_one_check_go_live_rules_version": _V})   # an old default, chosen again after the upgrade (the rollback)
    _restore(client, {"default_model": "probe"})
    assert load()["game_one_check_go_live_rules"] == _OLD_DEFAULT, "an unrelated import re-ran the rules upgrade over the admin's list"


def test_a_backup_with_one_marker_leaves_the_other_migration_alone(box):
    """The backup carries the go-live marker and an unrelated value, not the rules version: the box's own rules list, chosen after the upgrade, stands."""
    client, write, load = box
    write({"game_one_check_golive": True, "game_one_check_go_live_rules": _OLD_DEFAULT, "game_one_check_go_live_rules_version": _V})
    _restore(client, {"game_one_check_golive": True, "game_one_check": True})
    got = load()
    assert got["game_one_check_go_live_rules"] == _OLD_DEFAULT
    assert got["game_one_check_go_live_rules_version"] == _V


def test_a_backup_with_one_marker_keeps_the_rollback_it_did_not_restore(box):
    """The backup carries the rules list and its version, not the go-live marker or the switches: the box's own rolled-back switch stands."""
    client, write, load = box
    write({"game_one_check_golive": True, "game_one_check": False, "game_one_check_go_live_rules_version": _V})
    _restore(client, {"game_one_check_go_live_rules": ["fact-judge"], "game_one_check_go_live_rules_version": _V})
    got = load()
    assert got["game_one_check"] is False
    assert got["game_one_check_go_live_rules"] == ["fact-judge"]


# ── what must keep working: a backup that restores the old values a migration controls is migrated ──

def test_an_old_backup_with_the_old_rules_list_is_migrated(box):
    client, write, load = box
    write({"game_one_check_golive": True, "game_one_check_go_live_rules_version": _V})
    _restore(client, {"game_one_check_go_live_rules": _OLD_DEFAULT})   # an older backup: its list, no version
    assert load()["game_one_check_go_live_rules"] == st.DEFAULT_SETTINGS["game_one_check_go_live_rules"]


def test_an_old_backup_with_the_pre_go_live_switches_is_migrated(box):
    client, write, load = box
    write({"game_one_check_golive": True, "game_one_check_go_live_rules_version": _V})
    _restore(client, {"game_one_check": False, "game_one_check_judge": False})   # a backup from before go-live: the old defaults, no marker
    got = load()
    assert got["game_one_check"] is True and got["game_one_check_judge"] is True


def test_a_backup_that_carries_its_markers_is_restored_as_it_is(box):
    client, write, load = box
    write({"game_one_check_golive": True, "game_one_check_go_live_rules_version": _V})
    _restore(client, {"game_one_check_golive": True, "game_one_check": False, "game_one_check_go_live_rules": _OLD_DEFAULT, "game_one_check_go_live_rules_version": _V})
    got = load()
    assert got["game_one_check"] is False and got["game_one_check_go_live_rules"] == _OLD_DEFAULT


def test_a_restore_without_settings_writes_no_settings(box):
    client, write, load = box
    write({"game_one_check_golive": True, "game_one_check": False, "game_one_check_go_live_rules_version": _V})
    before = open(st.SETTINGS_FILE).read()
    r = client.post("/api/import", json={"presets": {}})
    assert r.status_code == 200
    assert open(st.SETTINGS_FILE).read() == before


# ── review of #4339: a backup with only one of the two switches migrates that switch only ──

@pytest.mark.parametrize("restored,kept", [("game_one_check_judge", "game_one_check"), ("game_one_check", "game_one_check_judge")])
def test_a_backup_with_one_switch_keeps_the_other_switchs_rollback(box, restored, kept):
    client, write, load = box
    write({"game_one_check_golive": True, kept: False, "game_one_check_go_live_rules_version": _V})   # this box rolled `kept` back
    _restore(client, {restored: False})   # an older backup: one switch at its pre-go-live default, no marker
    got = load()
    assert got[kept] is False, "the switch the backup did not supply lost its rollback"
    assert got[restored] is True, "the restored pre-go-live default is migrated"

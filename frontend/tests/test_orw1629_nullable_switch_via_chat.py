"""ORW-1629: a nullable switch (default None = follow the deployment) set from chat as "true"/"false"/"on"/"off" is saved as the boolean: it used to save the string and report success, and the loop ignored the string.
Roles only."""
import asyncio
import json

import pytest

import src.settings as st
import src.tool_implementations as ti


@pytest.fixture
def store(monkeypatch):
    box = {}
    monkeypatch.setattr(st, "load_settings", lambda: dict(box))
    monkeypatch.setattr(st, "save_settings", lambda s: box.update(s))
    return box


def _set(key, value):
    return asyncio.run(ti.do_manage_settings(json.dumps({"action": "set", "key": key, "value": value}), "u"))


@pytest.mark.parametrize("word,expected", [("true", True), ("on", True), ("false", False), ("off", False), ("No", False)])
def test_a_nullable_switch_saved_from_chat_is_the_boolean(store, word, expected):
    assert "game_one_check_no_stitch" in st.DEFAULT_SETTINGS and st.DEFAULT_SETTINGS["game_one_check_no_stitch"] is None
    out = _set("game_one_check_no_stitch", word)
    assert out.get("exit_code") == 0, out
    assert store["game_one_check_no_stitch"] is expected

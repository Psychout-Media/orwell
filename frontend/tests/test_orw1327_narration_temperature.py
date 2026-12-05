"""ORW-1327 (TC-7.2): the storyteller keeps its voice at the narration temperature (default 0.7) on the prose call, its rewrite, its continuation and its round-exhaustion synthesis; the reading call does not inherit it. Roles only."""
import asyncio
import importlib
import inspect
import re

import pytest

settings = importlib.import_module("src.settings")
al = importlib.import_module("src.agent_loop")
rc = importlib.import_module("src.reading_call")


def test_the_default_is_zero_point_seven_and_a_saved_value_is_followed(monkeypatch):
    assert settings.DEFAULT_SETTINGS["narration_temperature"] == 0.7
    monkeypatch.setattr(settings, "get_setting", lambda k, d=None: None if k == "narration_temperature" else d)
    assert settings.narration_temperature() == 0.7
    monkeypatch.setattr(settings, "get_setting", lambda k, d=None: 0.4 if k == "narration_temperature" else d)
    assert settings.narration_temperature() == 0.4


def test_the_rewrite_runs_at_the_same_temperature_as_the_first_draft(monkeypatch):
    lc = importlib.import_module("src.llm_core")
    seen = {}

    async def fake(*a, **k):
        seen.update(k)
        return "rewritten"
    monkeypatch.setattr(lc, "llm_call_async", fake)
    monkeypatch.setattr(settings, "narration_temperature", lambda: 0.55)
    asyncio.run(al._one_check_rewrite_text([{"role": "user", "content": "x"}], "u", "m", {}, 4096, "o"))
    assert seen["temperature"] == 0.55


def test_no_prose_path_carries_a_literal_temperature():
    """The continuation and the round-exhaustion synthesis take the setting or the loop's own value, never a literal."""
    redo = inspect.getsource(al._predisplay_redo_text)
    assert "temperature=narration_temperature()" in redo and not re.search(r"temperature=0\.\d", redo)
    src = inspect.getsource(al)
    synth = src[src.index("_synth_messages = list(messages)"):]
    synth = synth[:synth.index("_synth =")]
    assert "temperature=temperature" in synth and not re.search(r"temperature=0\.\d", synth)


def test_the_reading_call_does_not_inherit_narration_temperature():
    src = inspect.getsource(rc)
    assert "narration_temperature" not in src
    assert len(re.findall(r"temperature=0\.0", src)) >= 2

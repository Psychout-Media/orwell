"""World first, slice S0 (ORW-1247 / TC-2.2): the setting ORWELL_WORLD_FIRST (on by default since the turn contract was accepted), the per-turn opt-in carried to the engine, and no felt minutes under the setting.
Invented names only; no model is called."""
import asyncio
import importlib
import inspect
import json

import pytest

settings = importlib.import_module("src.settings")
pc = importlib.import_module("src.plan_commit")
al = importlib.import_module("src.agent_loop")
oe = importlib.import_module("src.orwell_engine")
ts = importlib.import_module("src.tool_schemas")
ch = importlib.import_module("routes.chat_helpers")

ROOMS = ["kitchen", "living-room", "backyard", "hallway", "diary-room"]
CAST = [{"id": "npc:1", "name": "Wren Alder"}, {"id": "npc:2", "name": "Bo Kestrel"}]


def _view():
    people = [CAST[0]]
    return {"present": people, "awake": ["npc:1"], "asleep": [], "known": CAST, "rooms": ROOMS, "room_names": None, "here": "living-room", "prev": None, "pending": None}


def _scene_obj():
    return {"act": "talk", "scene": {"withIds": ["npc:1"], "kind": "bonding", "content": "The player spoke with Wren.", "feltMinutes": 30}, "moves": []}


def _walk(x):
    """Every string key and value in a nested structure."""
    if isinstance(x, dict):
        for k, v in x.items():
            yield str(k)
            yield from _walk(v)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from _walk(v)
    elif isinstance(x, str):
        yield x


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "0")  # ORW-1247: unset is ON now; these cases test the setting off
    monkeypatch.delenv("ORWELL_FLAGS_OFF", raising=False)


def test_default_on_and_off_values(monkeypatch):
    # ORW-1247: ON for the shipped game when unset (Ryne, 2026-12-03: built means on); only a false value turns it off.
    monkeypatch.delenv("ORWELL_WORLD_FIRST", raising=False)
    assert settings.world_first_enabled() is True
    for v in ("1", "true", "yes", "on", "ON"):
        monkeypatch.setenv("ORWELL_WORLD_FIRST", v)
        assert settings.world_first_enabled() is True
    for v in ("0", "false", "no", "off", "OFF", ""):
        monkeypatch.setenv("ORWELL_WORLD_FIRST", v)
        assert settings.world_first_enabled() is False


def test_flags_off_profile_wins(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    monkeypatch.setenv("ORWELL_FLAGS_OFF", "1")
    assert settings.world_first_enabled() is False


def test_note_message_sends_the_opt_in_only_when_asked(monkeypatch):
    sent = []

    async def fake_call(name, args, user=None, **kw):
        sent.append((name, dict(args)))
        return {"accepted": True}

    monkeypatch.setattr(oe, "_call", fake_call)
    monkeypatch.setenv("ORWELL_BED_TRADES", "0")  # ORW-1157 sends its own opt-in by default; this test is about the world-first opt-in alone (the bed-trades request is pinned in test_note_message.py)
    asyncio.run(oe.note_message("m1", user="u"))
    asyncio.run(oe.note_message("m2", user="u", world_first=False))
    asyncio.run(oe.note_message("m3", user="u", world_first=True))
    assert sent[0] == ("noteMessage", {"messageId": "m1"})  # byte-identical to main
    assert sent[1] == ("noteMessage", {"messageId": "m2"})
    assert sent[2] == ("noteMessage", {"messageId": "m3", "worldFirst": True})


def test_chat_helper_passes_the_setting(monkeypatch):
    seen = []

    async def fake_note(mid, user=None, **kw):
        seen.append(dict(kw))
        return {"accepted": True, "beatSeq": 1}

    monkeypatch.setattr(oe, "note_message", fake_note)
    asyncio.run(ch.note_player_message("a", "u"))
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    asyncio.run(ch.note_player_message("b", "u"))
    assert "world_first" not in seen[0] or seen[0]["world_first"] is False
    assert seen[1].get("world_first") is True


# ---- TC-2.2 crit 1 and 2: no felt minutes under the setting -------------------------------------------------------------------------------------------------------

def test_setting_off_prompts_and_schemas_are_unchanged(monkeypatch):
    msgs = pc.build_messages("I ask Wren how she is", _view())
    assert "feltMinutes" in msgs[0]["content"]  # main's text, unchanged
    assert pc.SYSTEM in msgs[0]["content"]
    assert msgs[0]["content"] == pc.SYSTEM
    # ORW-1443 (S0c): compare against literal facts, not the code against itself. Off: the extraction text is the base text and names feltMinutes; the schemas still carry the field.
    assert al._scene_extract_instructions() == al._SCENE_EXTRACT_INSTRUCTIONS and "feltMinutes" in al._SCENE_EXTRACT_INSTRUCTIONS
    assert "feltMinutes" in al._merged_extract_instructions()
    assert "feltMinutes" in json.dumps(ts.FUNCTION_TOOL_SCHEMAS) and '"feltMinutes"' in json.dumps(ts.without_felt_minutes(ts.FUNCTION_TOOL_SCHEMAS))
    # and the setting does change them: the same call under the setting on loses the field (so the off assertions above can fail)
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    assert "feltMinutes" not in al._scene_extract_instructions() and "feltMinutes" not in json.dumps(ts.without_felt_minutes(ts.FUNCTION_TOOL_SCHEMAS))


def test_setting_on_no_schema_sent_to_a_model_names_felt_minutes(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    texts = []
    texts += [m["content"] for m in pc.build_messages("I ask Wren how she is", _view())]
    texts.append(al._scene_extract_instructions())
    texts.append(al._merged_extract_instructions())
    texts.append(json.dumps(ts.without_felt_minutes(ts.FUNCTION_TOOL_SCHEMAS)))
    for t in texts:
        assert "feltMinutes" not in t
    # the shared base list is never mutated (a later setting-off request must see main's schema)
    assert "feltMinutes" in json.dumps(ts.FUNCTION_TOOL_SCHEMAS)
    # the rest of each text survives: the scene object is still asked for, closed and well formed
    assert '"content":"<one past-tense sentence of what the PLAYER said or did toward them>"}' in pc.build_messages("x", _view())[0]["content"]
    assert '"kind":"<one of: bonding' in al._scene_extract_instructions()


def test_setting_on_ignores_a_felt_minutes_the_model_sends_anyway(monkeypatch):
    assert pc.validate(_scene_obj(), "I ask Wren how she is", _view())["scene"]["feltMinutes"] == 30  # off: as main
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    v = pc.validate(_scene_obj(), "I ask Wren how she is", _view())
    assert v["scene"]["withIds"] == ["npc:1"]
    assert v["scene"]["feltMinutes"] is None


def test_every_extraction_call_site_goes_through_the_setting_aware_text():
    src = inspect.getsource(al)
    body = src.replace("_SCENE_EXTRACT_INSTRUCTIONS = (", "", 1)
    uses = [ln for ln in body.splitlines() if "_SCENE_EXTRACT_INSTRUCTIONS" in ln and "def _scene_extract_instructions" not in ln]
    # only the accessor itself may read the constant
    assert len(uses) <= 2, uses
    assert "_SCENE_EXTRACT_INSTRUCTIONS" not in inspect.getsource(al._merged_extract_instructions)
    assert "_SCENE_EXTRACT_INSTRUCTIONS" not in inspect.getsource(al._auto_record_scene)


def test_startup_line_says_state_and_source_only(monkeypatch):
    # ORW-1247: read from the journal on dev and prod; a boolean and a source word, never an environment value.
    monkeypatch.delenv("ORWELL_WORLD_FIRST", raising=False)
    monkeypatch.delenv("ORWELL_FLAGS_OFF", raising=False)
    assert settings.world_first_startup_line() == "world_first=on (source: default)"
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "0")
    assert settings.world_first_startup_line() == "world_first=off (source: env)"
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "yes")
    assert settings.world_first_startup_line() == "world_first=on (source: env)"
    monkeypatch.delenv("ORWELL_WORLD_FIRST")
    monkeypatch.setenv("ORWELL_FLAGS_OFF", "1")
    assert settings.world_first_startup_line() == "world_first=off (source: env)"


def test_startup_logs_the_line():
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[1] / "app.py").read_text()
    assert "world_first_startup_line" in src.split("async def _startup_event", 1)[1].split("async def ", 1)[0]

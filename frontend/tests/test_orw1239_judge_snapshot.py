"""ORW-1239 - the faithfulness judge reads the snapshot the narrator wrote from (the start of the turn), at
temperature 0, and its prompt no longer calls the time block the end-of-turn state. Roles only; no names."""
import asyncio
import json

from src.agent_loop import _faith_build_start_snapshot, _faith_check
from src.faithfulness import FaithfulnessJudge

_TIME_SLIP = json.dumps({"dimension": "time", "classification": "closed", "lever": "reground",
                         "rationale": "an asleep houseguest acts awake"})
_CLEAN = json.dumps({"dimension": "none", "classification": "none", "lever": "none", "rationale": "ok"})


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _start_state():  # what the narrator was given: evening, nobody asleep, role A in the room
    return {"week": 2, "phase": "veto", "timeOfDay": "evening", "clockLabel": "7:30pm, Day 3",
            "daySchedule": {"next": "veto-competition", "tomorrow": False, "phase": "evening", "due": False},
            "whereabouts": {"room": "kitchen", "present": [{"id": "npc:1", "name": "Present Role A"}]},
            "asleep": [], "room": "kitchen", "present": ["npc:1"]}


def _end_state():  # after the engine ticked: night, two houseguests put to bed, role A left
    return {"week": 2, "phase": "veto", "timeOfDay": "night", "clockLabel": "11:30pm, Day 3",
            "daySchedule": {"next": "veto-competition", "tomorrow": True, "phase": "afternoon", "due": False},
            "whereabouts": {"room": "kitchen", "present": []}, "room": "hall", "present": [],
            "asleep": [{"id": "npc:2", "name": "Sleeper Role A"}, {"id": "npc:3", "name": "Sleeper Role B"}]}


def _setup(monkeypatch, tmp_path, judge_fn, end_state):
    from src import settings as _s
    from src.settings import save_settings
    monkeypatch.setattr(_s, "SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.setattr(_s, "_settings_cache", None)
    monkeypatch.delenv("ORWELL_FAITHFULNESS_MODE", raising=False)
    save_settings({"faithfulness_mode": "active"})

    async def _state(*a, **k):
        return end_state

    async def _visible(*a, **k):
        return {"knowledge": []}
    monkeypatch.setattr("src.orwell_engine.get_game_state", _state)
    monkeypatch.setattr("src.orwell_engine.get_visible_state", _visible)
    resolve_kwargs = []

    async def _resolve(owner=None, **kw):
        resolve_kwargs.append(kw)
        return judge_fn
    monkeypatch.setattr("src.orwell_cast_authoring._resolve_llm_fn", _resolve)
    logged = []
    monkeypatch.setattr("src.log_rings.record_overseer", lambda *a, **k: logged.append((a, k)))
    from routes import chat_helpers
    store = {}
    monkeypatch.setattr(chat_helpers, "_DESYNC_REGROUND", store)
    return logged, store, resolve_kwargs


def _snapshot(monkeypatch, state):
    async def _state(*a, **k):
        return state
    monkeypatch.setattr("src.orwell_engine.get_game_state", _state)
    return _run(_faith_build_start_snapshot("u1"))


def _check(snap, **kw):
    return _faith_check("Evening light fills the kitchen and the house is lively.", claim_bearing=True,
                        engaged_scene=False, owner="u1", endpoint_url="http://x", model="m", headers={},
                        last_user="hi", start_snapshot=snap, **kw)


def test_snapshot_carries_the_start_time_block_and_presence(monkeypatch):
    snap = _snapshot(monkeypatch, _start_state())
    assert snap["time"]["partOfDay"] == "evening" and snap["time"]["asOf"] == "turn-start"
    assert snap["time"]["asleep"] == []
    assert snap["board"]["room"] == "kitchen"


def test_sleepers_added_after_the_narration_do_not_produce_a_time_verdict(monkeypatch, tmp_path):
    seen = []

    def judge(prompt):
        seen.append(prompt)
        proj = prompt.split("PROJECTION:\n", 1)[1]
        return _TIME_SLIP if "Sleeper Role" in proj else _CLEAN   # a faithful judge flags only what the view shows
    snap = _snapshot(monkeypatch, _start_state())
    logged, store, _kw = _setup(monkeypatch, tmp_path, judge, _end_state())
    _run(_check(snap, time_advanced=True))
    assert seen and "Sleeper Role" not in seen[0].split("PROJECTION:\n", 1)[1]
    assert store == {} and not any(a[1] == "faith:time" for a, _k in logged)


def test_a_narration_that_contradicts_the_start_view_still_gets_its_verdict(monkeypatch, tmp_path):
    start = _start_state()
    start["asleep"] = [{"id": "npc:2", "name": "Sleeper Role A"}]

    def judge(prompt):
        proj = prompt.split("PROJECTION:\n", 1)[1]
        return _TIME_SLIP if "Sleeper Role A" in proj else _CLEAN
    snap = _snapshot(monkeypatch, start)
    logged, store, _kw = _setup(monkeypatch, tmp_path, judge, _end_state())
    _run(_check(snap, time_advanced=True))
    assert any(a[1] == "faith:time" for a, _k in logged)
    assert store.get("u1")


def test_the_judge_request_runs_at_temperature_zero(monkeypatch, tmp_path):
    snap = _snapshot(monkeypatch, _start_state())
    _logged, _store, kws = _setup(monkeypatch, tmp_path, lambda p: _CLEAN, _end_state())
    _run(_check(snap))
    assert kws and kws[0].get("temperature") == 0


def test_the_prompt_does_not_call_the_time_block_end_of_turn_when_it_is_the_start_view():
    p = FaithfulnessJudge(lambda p: "").build_prompt(
        "narr", {"time": {"partOfDay": "evening", "asOf": "turn-start"}})
    assert "END of the turn" not in p and "START of the turn" in p


def test_without_a_snapshot_a_time_advancing_turn_withholds_time_and_presence(monkeypatch, tmp_path):
    seen = []
    _logged, _store, _kw = _setup(monkeypatch, tmp_path, lambda p: (seen.append(p), _CLEAN)[1], _end_state())
    _run(_check(None, time_advanced=True))
    proj = json.loads(seen[0].split("PROJECTION:\n", 1)[1])
    assert "time" not in proj and "room" not in proj["board"] and "present" not in proj["board"]

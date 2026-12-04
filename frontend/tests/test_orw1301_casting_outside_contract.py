"""ORW-1301 (TC-3.13): the casting interview is outside the turn contract. Drives the REAL stream_agent_loop in casting mode with a stubbed model:
  * the one check and the engine-facts plain line never run on a casting turn, even with the settings that turn them on for a game turn (and an empty reply is not covered by a plain line);
  * a casting answer is recorded exactly once: when the narrator calls updateCasting the front end's extraction belt does not record it again, and when the narrator does not, the belt records it once.
Roles only; `playerName` is the non-name token "P"."""
import asyncio
import json

from src import agent_loop as al

_NAME_ONLY = {"ready": True, "finalizable": False, "known": {"playerName": "P"},
              "missing": ["backstory", "motivation"], "next": "their life outside the house"}


def _drive(monkeypatch, *, model_events, extraction_reply="", last_user="My name is P", settings=None):
    vals = dict(settings or {})
    monkeypatch.delenv("ORWELL_GAME_BUILD", raising=False)
    monkeypatch.setattr(al, "get_setting", lambda key, default=None: vals.get(key, default))
    import src.settings as st
    real = st.get_setting
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: vals[k] if k in vals else real(k, d))
    import src.tool_index as ti
    monkeypatch.setattr(ti, "get_tool_index", lambda: None)
    monkeypatch.setattr(al, "_player_turn_is_lull", lambda messages: True)

    import src.orwell_engine as oe

    async def fake_state(user=None):
        return {"started": False, "moment": "character-creation", "casting": _NAME_ONLY}
    monkeypatch.setattr(oe, "get_game_state", fake_state)

    recorded = []

    async def spy_update(fields, user=None):
        recorded.append(dict(fields))
        return {"ready": True}
    monkeypatch.setattr(oe, "update_casting", spy_update)

    async def extract(*a, **k):
        return extraction_reply
    monkeypatch.setattr("src.llm_core.llm_call_async", extract)

    import src.tool_implementations as timpl

    async def never_finalize(content, owner=None):
        return {"output": json.dumps({"started": False}), "exit_code": 0}
    monkeypatch.setattr(timpl, "do_create_character", never_finalize)

    forbidden = []
    import src.one_check_turn as oct
    import src.predisplay_check as pdc

    async def no_check(*a, **k):
        forbidden.append("check_turn")
        raise AssertionError("the one check ran on a casting turn")
    monkeypatch.setattr(oct, "check_turn", no_check)
    real_plain = pdc.plain_line

    def no_plain(*a, **k):
        forbidden.append("plain_line")
        return real_plain(*a, **k)
    monkeypatch.setattr(pdc, "plain_line", no_plain)

    rounds = []

    async def fake_stream(candidates, messages, **kwargs):
        rounds.append(1)
        # the scripted events go out on the FIRST model call only; a continuation round (after a tool result) just narrates
        for e in (model_events if len(rounds) == 1 else [_NARRATION]):
            yield e
        yield "data: [DONE]\n\n"
    monkeypatch.setattr(al, "stream_llm_with_fallback", fake_stream)

    deltas = []

    async def drive():
        gen = al.stream_agent_loop(
            "https://openrouter.ai/api/v1/chat/completions", "deepseek/deepseek-v4-pro",
            [{"role": "system", "content": "You are the casting producer."}, {"role": "user", "content": last_user}],
            owner="P", game_mode="casting", max_rounds=3)
        async for chunk in gen:
            if chunk.startswith("data: ") and not chunk.startswith("data: [DONE]"):
                try:
                    d = json.loads(chunk[6:])
                except Exception:
                    continue
                if "delta" in d and not d.get("thinking"):
                    deltas.append(d["delta"])

    al._CASTING_STALL_LEVEL.pop("P", None)
    al._CASTING_SUBSTANCE_LEVEL.pop("P", None)
    asyncio.new_event_loop().run_until_complete(drive())
    return deltas, recorded, forbidden


_SETTINGS_ON = {"game_hold_until_checked": True, "game_one_check": True, "game_one_check_judge": True}
_NARRATION = 'data: {"delta": "The producer smiles. Tell me who you are outside the house."}\n\n'


def test_the_one_check_and_the_plain_line_never_run_on_a_casting_turn(monkeypatch):
    deltas, _rec, forbidden = _drive(monkeypatch, model_events=[_NARRATION], settings=_SETTINGS_ON)
    assert forbidden == [], "no check and no plain line in casting"
    assert "".join(deltas).strip(), "the producer's words reach the player as written"


def test_an_empty_casting_reply_is_not_covered_by_a_plain_line(monkeypatch):
    deltas, _rec, forbidden = _drive(monkeypatch, model_events=[], settings=_SETTINGS_ON)
    assert "plain_line" not in forbidden and "check_turn" not in forbidden


def test_a_casting_answer_the_narrator_recorded_is_not_recorded_again_by_the_extraction(monkeypatch):
    tool = 'data: ' + json.dumps({"type": "tool_calls", "calls": [
        {"id": "c1", "name": "updateCasting", "arguments": json.dumps({"playerName": "P"})}]}) + '\n\n'
    extraction = json.dumps({"fields": {"playerName": "P"}})
    _d, recorded, _f = _drive(monkeypatch, model_events=[tool, _NARRATION], extraction_reply=extraction)
    names = [r for r in recorded if r.get("playerName") == "P"]
    assert len(names) == 1, f"the answer is recorded once, not by the tool and again by the extraction (got {len(names)})"


def test_a_casting_answer_the_narrator_did_not_record_is_recorded_once_by_the_extraction(monkeypatch):
    extraction = json.dumps({"fields": {"playerName": "P"}})
    _d, recorded, _f = _drive(monkeypatch, model_events=[_NARRATION], extraction_reply=extraction)
    assert len([r for r in recorded if r.get("playerName") == "P"]) == 1

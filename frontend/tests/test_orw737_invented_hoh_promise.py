"""ORW-737: the narrator has the Head of Household promise the player safety the engine never decided ("your name doesn't go up" and a handshake). Driven through the REAL `stream_agent_loop`: the
engine's state names who has made no promise, the one check's fact judge is handed that line, and the sentence is rewritten BEFORE the player sees it, so the voiced-promise belt (which reads the
shown text) records nothing. When the engine does hold the promise, the line is absent, the reply is shown as written and recorded as before. Narrator, judge, rewrite and engine are stubs; the
judge stub can only report "promise" when the call it receives carries the engine's line. Roles only."""
import asyncio
import json
import re

import pytest

import src.agent_tools  # noqa: F401  (import order: agent_tools before routes.chat_helpers)

ROSTER = [{"id": "npc:1", "name": "Contestant Alpha", "status": "active"}, {"id": "npc:2", "name": "Contestant Beta", "status": "active"}]
PROMISE = '"Your name doesn\'t go up. You have my word," Contestant Alpha says, and shakes your hand on it.'
HEDGED = "Contestant Alpha turns the mug in their hands and says they have not decided a thing yet."
OWED = [{"name": "Contestant Alpha", "about": "nomination"}]


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    from src import agent_loop as al, one_check
    from routes import chat_helpers as ch
    from src.one_check_rules import fact_judge as fj
    one_check.reset_registry()
    fj.reset_stats()
    for name in ("_SILENT_FORCE_ADVANCE_STREAK", "_ADVANCE_STALL_LEVEL", "_ADVANCE_STALL_FLAGS", "_TURNS_SINCE_PROGRESS", "_ANTI_STALE_CAP_HOLDS", "_LOOP_STREAK"):
        d = getattr(al, name, None)
        if isinstance(d, dict):
            d.clear()
    al._forget_season_pacing("u737")
    ch._forget_season_pacing("u737")
    monkeypatch.setenv("ORWELL_READING_CALL", "0")  # the stub narrator scripts its own turn
    yield
    one_check.reset_registry()
    fj.reset_stats()


def _drive(monkeypatch, unpromised, judge_down=None, reply=PROMISE, judge_words=("my word", "name doesn")):
    from src import agent_loop as al, engine_read_cache
    import src.llm_core as lc
    import src.orwell_engine as oe
    import src.tool_index as ti
    from src.one_check_rules import fact_judge as fj

    monkeypatch.setenv("ORWELL_GAME_BUILD", "1")
    monkeypatch.setattr(ti, "get_tool_index", lambda: None)
    monkeypatch.setattr(al, "_loop_break_streak_update", lambda *a, **k: False)
    engine_read_cache.clear()
    state = {"phase": "nominations", "moment": "social", "week": 1, "beatSeq": 1, "pending": None, "house": ROSTER, "started": True,
             "whereabouts": {"room": "kitchen", "present": [ROSTER[0]]}, **({"unpromised": unpromised} if unpromised else {})}
    seen = {"ledger": [], "records": [], "judged": [], "notes": []}

    async def fake_state(*a, **k):
        return json.loads(json.dumps(state))

    async def fake_ledger(*a, **k):
        return list(seen["ledger"])

    async def fake_record(content, with_ids=None, **k):
        seen["records"].append(k.get("promise"))
        if k.get("promise"):
            seen["ledger"].append({"speaker": k["promise"]["from"], "kind": "promise"})
        return {"eventId": "evt:1"}

    async def fake_advance(*a, **k):
        return {"beatSeq": 2, "pending": None, "event": None}

    for n, f in (("get_game_state", fake_state), ("get_game_state_polled", fake_state), ("open_ledger_here", fake_ledger), ("record_interaction", fake_record), ("advance_game", fake_advance)):
        monkeypatch.setattr(oe, n, f)

    if judge_down == "off":
        monkeypatch.setattr(fj, "_setting", lambda name, default: False if name == "game_one_check_judge" else default)
    if judge_down == "timeout":
        monkeypatch.setattr(fj, "timeout_s", lambda: 0.2)

    async def judge(url, model, messages, tools, **kw):
        seen["judged"].append(messages)
        if judge_down == "timeout":
            await asyncio.sleep(5)
        keys = tools[0]["function"]["parameters"]["properties"]["contradictions"]["items"]["properties"]["key"]["enum"]
        owes = "NO PROMISE GIVEN: Contestant Alpha has not promised to keep the player off the block" in messages[-1]["content"] and "promise" in keys
        lines = re.findall(r"^\((\d+)\) (.*)$", messages[-1]["content"], re.M)
        return [{"name": fj.TOOL_NAME, "arguments": {"contradictions": [{"sentence": int(n), "key": "promise"} for n, line in lines if owes and any(w in line for w in judge_words)]}}]

    monkeypatch.setattr(fj, "_endpoint", lambda owner: ("http://judge.invalid/v1", "probe-utility", {}))
    monkeypatch.setattr(lc, "llm_tool_call_async", judge)

    async def rewrite(msgs, *a, **k):
        seen["notes"].append(msgs[-1]["content"])
        return HEDGED

    monkeypatch.setattr(al, "_one_check_rewrite_text", rewrite)

    async def extract(*a, **k):
        msgs = k.get("messages") or []
        text = " ".join(str(m.get("content")) for m in msgs)
        if "voiced in this Big Brother scene about how they will vote" not in text or "doesn't go up" not in str(msgs[-1].get("content")):
            return ""
        return '{"promises":[{"by":"npc:1","about":"player","kind":"loyal","line":"Your name doesn\'t go up."}]}'

    monkeypatch.setattr(lc, "llm_call_async", extract)

    async def _no(*a, **k):
        return False

    for n in ("_auto_record_scene", "_auto_record_deal", "_auto_confide", "_auto_expose_secret", "_auto_trade_secret", "_auto_move_player", "_auto_move_npc", "_auto_answer_deal_offer", "_auto_alliance"):
        monkeypatch.setattr(al, n, _no)

    async def stream(candidates, messages, **kwargs):
        yield "data: " + json.dumps({"delta": reply}) + "\n\n"
        yield "data: " + json.dumps({"type": "finish", "reason": "stop"}) + "\n\n"
        yield "data: [DONE]\n\n"

    monkeypatch.setattr(al, "stream_llm_with_fallback", stream)

    async def go():
        shown = ""
        async for chunk in al.stream_agent_loop("https://api.deepseek.com/chat/completions", "deepseek-flash",
                                                [{"role": "system", "content": "You are the narrator."}, {"role": "user", "content": "Am I going up?"}],
                                                max_rounds=3, game_mode="game", owner="u737"):
            if chunk.startswith("data: {"):
                d = json.loads(chunk[6:])
                if d.get("delta") and not d.get("thinking"):
                    shown += d["delta"]
        return shown

    return asyncio.run(go()), seen


def test_a_promise_the_engine_never_decided_is_not_shown_and_not_recorded(monkeypatch):
    shown, seen = _drive(monkeypatch, OWED)
    assert shown.strip() == HEDGED, shown
    assert seen["records"] == [] and seen["ledger"] == [], "nothing the player never saw is written"
    assert len(seen["notes"]) == 1 and "Contestant Alpha has not promised to keep you off the block" in seen["notes"][0]


def test_a_promise_the_engine_holds_is_shown_as_written_and_recorded(monkeypatch):
    shown, seen = _drive(monkeypatch, None)
    assert shown.strip() == PROMISE and seen["notes"] == []
    assert seen["records"] == [{"what": "no-nominate", "from": "npc:1"}]
    assert all("NO PROMISE" not in json.dumps(m) and 'key "promise"' not in m[0]["content"] for m in seen["judged"]), "a turn with nobody owing a promise sends the measured call"


@pytest.mark.parametrize("down", ["off", "timeout"])
def test_when_the_judge_is_off_or_times_out_the_promise_is_shown_and_the_engine_then_holds_it(monkeypatch, down):
    """ORW-737: the judge fails open (`fact_judge`: off, no model, a timeout or an error return no hits). The reply is then shown as written, and the voiced-promise belt records what the player was
    shown, so the engine HOLDS what they were told: it can be kept or broken like any other word, and nothing is shown that the ledger does not carry. Nothing is rewritten and nothing hangs."""
    shown, seen = _drive(monkeypatch, OWED, judge_down=down)
    assert shown.strip() == PROMISE, shown
    assert seen["notes"] == [], "no rewrite without a judge finding"
    assert seen["records"] == [{"what": "no-nominate", "from": "npc:1"}], "what was shown is what the engine holds"
    if down == "off":
        assert seen["judged"] == [], "an off judge is never called"


TWO = ('"Your name doesn\'t go up. You have my word," Contestant Alpha says.\n\n'
       'Then Contestant Alpha leans in. "And if I hold the veto, I will use the veto on you. I swear it," they say, and they shake your hand on it.')


def test_two_invented_promises_in_one_reply_are_both_taken_out(monkeypatch):
    """ORW-1576: two invented promises (the block and the veto) in one reply. The judge reports a sentence per promise; both must reach the rewrite note, so neither is shown."""
    shown, seen = _drive(monkeypatch, OWED, reply=TWO, judge_words=("my word", "name doesn", "use the veto", "I swear"))
    assert shown.strip() == HEDGED, shown
    assert seen["records"] == [] and seen["ledger"] == []
    assert len(seen["notes"]) == 1 and seen["notes"][0].count("has not promised") >= 2, seen["notes"]

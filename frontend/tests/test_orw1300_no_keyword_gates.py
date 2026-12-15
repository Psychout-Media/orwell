"""ORW-1300 (TC-3.12): no keyword gate decides what the player meant.

The pattern gates in `act_first` (prefilter, no-cue, ungrounded, plain-acts, search-cue, move-veto, bed-veto, step-veto) are removed; the reading call decides; act-first's own model round reads only a turn
the reading did not read (ORW-1649: on a read turn act-first takes the reading's proposals). The ORW-1184 to 1187 gate misses (a plain move vetoed, a real act pre-filtered as 'nothing to commit', a search the cue missed, a sleep the
bed-intent and step-veto refused) are written here as fresh role-only lines. Each decide-level line was refused by the removed gate on main; each reading-level case commits from a stubbed reading.
No real model is called."""
import asyncio
import importlib
import json
import pathlib
import re

import pytest

importlib.import_module("src.agent_tools")
af = importlib.import_module("src.act_first")
rd = importlib.import_module("src.reading_dispose")
pm = importlib.import_module("src.orwell_player_move")
ti = importlib.import_module("src.tool_implementations")

ROOMS = ["kitchen", "backyard", "living-room", "bedroom-a", "bedroom-b", "lounge", "landing"]
CTX = {"here": "living-room", "people": ["Kai Lorn"], "room_names": None, "pending_kind": None, "sleep_ok": False}
SRC = pathlib.Path(__file__).resolve().parents[1]
NOACT = [{"name": "noAction", "arguments": {}}]


def _decide(text, calls, **ctx):
    seen = []

    async def call(**k):
        seen.append(k)
        return calls

    d = asyncio.run(af.decide(text, ROOMS, ctx={**CTX, **ctx}, fence="", call=call))
    return d, seen


# ── ORW-1184: a plain move the veto refused (a question mark, a not-a-move word, a subject that is not "I") ─────────────────────────
@pytest.mark.parametrize("text", ["check out the kitchen", "On to the kitchen", "kitchen now, I think I'll head there", "Kitchen for me, ok? heading there", "I'm heading to the kitchen to find Kai"])
def test_1184_a_move_the_model_calls_commits_with_no_move_veto(text):
    d, seen = _decide(text, [{"name": "moveTo", "arguments": {"rooms": ["kitchen"]}}])
    assert seen and d["acts"] == [("moveTo", {"room": "kitchen"})] and d["outcome"] == "acted"


# ── ORW-1185: a real act the 'ungrounded' pre-filter answered noAction for without asking (here a sleep said with no sleep word) ────────
@pytest.mark.parametrize("text", ["shutting my eyes until morning", "need some shut-eye now"])
def test_1185_a_sleep_with_no_sleep_word_reaches_the_model_and_commits(text):
    d, seen = _decide(text, [{"name": "turnIn", "arguments": {}}], sleep_ok=True)
    assert seen and d["acts"] == [("turnIn", {})]


@pytest.mark.parametrize("text", ["Nice weather in this house.", "zzz plain words", "I smile at Kai"])
def test_1185_a_message_with_nothing_act_like_is_still_read_and_its_noAction_commits_nothing(text):
    d, seen = _decide(text, NOACT)
    assert len(seen) == 1 and d["acts"] == [] and d["outcome"] == "noAction"


# ── ORW-1186 / ORW-1187 / ORW-1184 through the reading alone: the stubbed reading's proposal is what the engine commits ───────────────────
ROSTER = {"hg1": "Kai Lorn", "hg2": "Bravo Reed"}


def P(kind, ids=(), room=None):
    return {"kind": kind, "targets": {"ids": list(ids), "room": room}, "words": "x", "pressed": []}


class Eng:
    def __init__(self, tod="night"):
        self.calls, self.tod = [], tod

    async def game_status(self, user=None):
        return {"pending": {}, "timeOfDay": self.tod, "started": True}

    async def whereabouts(self, user=None, **k):
        return {"room": "living-room"}

    async def get_game_state(self, user=None, **k):
        return {"started": True, "house": [{"id": i, "name": n, "status": "active"} for i, n in ROSTER.items()]}

    async def resolve_player_move(self, text, key=None, user=None, previous_reply=None, skip=None, max_legs=None):
        self.calls.append((text, key, skip))
        return {"playerMove": None, "whereabouts": {}, "search": {"target": "x", "outcome": "found", "legs": [1]}}


@pytest.fixture
def _on(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    monkeypatch.setenv("ORWELL_READING_CALL", "1")
    pm._DECIDED.discard("u")
    af.take_stash("u")
    moved = []

    async def fake_move(content, owner=None):
        room = json.loads(content)["room"]
        moved.append(room)
        return {"output": json.dumps({"room": room}), "exit_code": 0}

    monkeypatch.setattr(ti, "do_move_to", fake_move)
    return moved


def _dispose(text, props, eng=None, outcome="read"):
    eng = eng or Eng()
    reading = {"proposals": props, "outcome": outcome, "latencyMs": 1.0}
    return asyncio.run(rd.dispose_before_narrator(text, "u", "m1", engine=eng, reading=reading)), eng


def test_1184_the_reading_alone_moves_the_player_whatever_the_wording(_on):
    ok, _ = _dispose("kitchen for me, ok? heading there", [P("move", room="kitchen")])
    assert ok is True and _on == ["kitchen"]


def test_1186_the_reading_alone_starts_a_search(_on):
    ok, eng = _dispose("I'm off looking for Kai", [P("search", ids=["hg1"])])
    assert ok is True and any("I look for Kai Lorn" in c[0] for c in eng.calls)


def test_1186_since_orw1649_a_search_the_words_do_not_order_is_dropped_by_the_search_order_check(_on):
    # ORW-1649 (Coordinator ruling): the reading's own commits go through act-first's validators too, so "somebody get me Kai" (no order the search-order check knows) commits nothing here and the
    # ordinary paths run. A known cost against the ORW-1186 row; the search-order check's own follow-on owns it.
    ok, eng = _dispose("somebody get me Kai", [P("search", ids=["hg1"])])
    assert ok is False and not any("I look for" in c[0] for c in eng.calls)


def test_1187_the_reading_alone_turns_the_player_in(_on):
    ok, _ = _dispose("ok, I'm going to sleep now", [P("bed")], Eng("night"))
    assert ok is True and af.take_stash("u")["pending"] == [("turnIn", {})]


def test_1187_since_orw1649_a_sleep_the_bed_check_does_not_read_is_dropped(_on):
    # ORW-1649 (Coordinator ruling): the bed check (bed-intent, kept until its follow-on) now also guards the reading's own turnIn, so a sleep said with no bed words commits nothing here. Known cost
    # against the ORW-1187 row; the bed-intent follow-on owns it.
    ok, _ = _dispose("shutting my eyes until morning", [P("bed")], Eng("night"))
    st = af.take_stash("u")
    assert ok is False and not (st and st.get("pending"))


def test_fail_soft_a_failed_reading_leaves_the_turn_to_the_ordinary_path(_on):
    for outcome in ("fallback:error", "fallback:timeout", "fallback:empty"):
        ok, eng = _dispose("go to the kitchen", [P("talk")], outcome=outcome)
        assert ok is False and _on == [] and eng.calls == []


def test_fail_soft_a_failed_act_first_round_commits_nothing_and_the_ordinary_parser_runs(monkeypatch):
    monkeypatch.setenv("ORWELL_ACT_FIRST", "1")

    async def boom(**k):
        raise RuntimeError("down")

    class Sess:
        endpoint_url = "https://api.deepseek.com"
        model = "deepseek-flash"

    eng = Eng("afternoon")
    assert asyncio.run(pm.act_first_before_narrator("I go to the kitchen", "u", "m1", sess=Sess(), engine=eng, call=boom)) is False
    assert eng.calls == []


# ── the structural proof ──────────────────────────────────────────────────────────────────────────────────────────────────────────
REMOVED = ("prefilter", "has_cue", "can_commit_nothing", "plain_acts", "search_cue", "room_vetoed", "move_vetoed", "bed_vetoed", "step_vetoed", "clause_vetoed")
#: The `gate_log.logged(` callers that stay, each with the reason it is not one of the removed act_first intent gates. Nothing else may use the decorator.
STAYING = {
    ("src/act_first.py", "act-first-accept"): "accept_intent: commits only on an engine fact (a standing invitation) and a closed list of yes phrasings; its own follow-on",
    ("src/agent_loop.py", "bed-intent"): "the agent loop's bedtime belts and the sleep offer (_player_means_bed_now); its own follow-on",
    ("src/agent_gates.py", "belt-want-record"): "an after-reply belt on the narration, not a reading of the player's words",
}


def test_no_removed_act_first_gate_is_defined_or_called_anywhere_in_the_front_end():
    for name in REMOVED:
        assert not hasattr(af, name), name
    hits = []
    for path in list((SRC / "src").glob("*.py")) + list((SRC / "routes").glob("*.py")):
        text = path.read_text()
        for name in REMOVED:
            if re.search(r"\b(?:af|act_first|_af)\." + name + r"\b", text):
                hits.append((path.name, name))
    assert hits == [], hits


def test_gate_log_logged_has_no_caller_in_the_player_turn_path_beyond_the_named_ones():
    found = set()
    for path in list((SRC / "src").glob("*.py")) + list((SRC / "routes").glob("*.py")):
        if path.name == "gate_log.py":
            continue
        for m in re.finditer(r"gate_log\.logged\(\s*\"([a-z-]+)\"", path.read_text()):
            found.add((f"{path.parent.name}/{path.name}", m.group(1)))
    assert found == set(STAYING), (found, "a gate_log.logged caller was added or one of the named ones went; update STAYING with the reason")
    assert not any(g.startswith("act-first-") and g != "act-first-accept" for _, g in found)
    assert not any(g in ("search-cue", "move-veto", "bed-veto", "step-veto") for _, g in found)


def test_act_first_declares_no_gates_switch_and_gate_log_lists_only_the_staying_gates():
    import inspect
    gl = importlib.import_module("src.gate_log")
    assert "gates" not in inspect.signature(af.decide).parameters
    assert set(gl.GATES) == {g for _, g in STAYING} | {"belt-want-advance", "belt-want-approach"}

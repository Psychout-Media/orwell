"""ORW-1313 (TC-5.3): promises, plans, offers and invitations are recorded from the SHOWN reply. Real game-turn loop, stubbed model and engine, invented names.

Test 1: the open ledger records a houseguest's plan ("if you want to talk tomorrow, there's coffee, I'll be around") from the shown reply, kind plan, before the turn ends (the witnesses
are the engine's: tests/unit/openLedgerSnapshotHearers1313.test.ts pins them to the frozen turn).
Test 2: a model tool call on the DRAFT carried a houseguest's assurance; the one check replaced that draft. What was shown is what counts: the voiced-promise back-fill reads the shown
reply and is NOT stood down for that houseguest (on main it was, because the draft's tool call had credited them, so a promise the rewrite still voiced was never re-derived).
On a turn the check passed, the tool's assurance stands and the back-fill is stood down for them as before (no double record)."""
import json

import pytest

from test_one_check_wired import _on, _rw  # noqa: F401  (the registry reset fixture rides along)
from test_one_check_wired_review import _drive2
from test_orw1235_whole_reply import _PHANTOM

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off"), pytest.mark.usefixtures("converted_rules_promoted")]

@pytest.fixture(autouse=True)
def _reading_call_off(monkeypatch):
    """ORW-1300: these tests script the narrator's own turn with a stub model, which is the reading-call-off (rollback) path."""
    monkeypatch.setenv("ORWELL_READING_CALL", "0")


TAL, ANA = "Tal Moss", "Ana Reed"
T_ID, A_ID = "npc:1", "npc:2"  # canonical ids: the tool resolves anything else against the house
STATE = {"whereabouts": {"room": "living-room", "present": [{"id": T_ID, "name": TAL}, {"id": A_ID, "name": ANA}], "nearby": []},
         "house": [{"id": T_ID, "name": TAL, "status": "active"}, {"id": A_ID, "name": ANA, "status": "active"}, {"id": "npc:3", "name": "Bo Lane", "status": "active"}], "beatSeq": 3}
PLAN = f"{TAL} tops up his mug and nods at you. \"If you want to talk tomorrow, there's coffee, I'll be around.\" {ANA} rolls her eyes at the both of you."
VOTE_LINE = f"{TAL} leans across the counter. \"You have my vote this week, I promise.\" {ANA} pretends not to hear."
REWRITE = f"{TAL} leans across the counter. \"You have my vote this week, I promise.\" {ANA} keeps stirring her tea."
RI = [{"name": "recordInteraction", "arguments": json.dumps({"content": f"{TAL} promised the player his vote.", "withIds": [T_ID],
                                                              "assurance": {"kind": "vote", "by": T_ID}})}]


@pytest.fixture
def ledger(monkeypatch):
    """The open-ledger side record runs for real, with its model call stubbed and its engine write captured."""
    from src import orwell_engine as oe, orwell_open_ledger as ol, orwell_show_brief as sb
    writes: list = []
    monkeypatch.setattr(sb, "show_brief_enabled", lambda: True)
    monkeypatch.setattr(oe, "engine_flag", lambda name, default=None: True)

    async def wa(user=None):
        return {"room": "living-room", "present": [{"id": T_ID, "name": TAL}, {"id": A_ID, "name": ANA}], "nearby": []}
    monkeypatch.setattr(oe, "whereabouts", wa)

    async def here(user=None):
        return []
    monkeypatch.setattr(oe, "open_ledger_here", here)

    async def rec(payload, user=None):
        writes.append(payload)
        return {"accepted": True, "entryId": f"ol-{len(writes)}"}
    monkeypatch.setattr(oe, "record_open_ledger", rec)
    real = ol.capture_open_ledger

    async def capture(narration, present, llm, write, *a, **k):
        async def extractor(messages):
            body = messages[-1]["content"]
            if "coffee" not in body:
                return '{"entries":[],"resolutions":[]}'
            return json.dumps({"entries": [{"text": "If you want to talk tomorrow, there's coffee, I'll be around.", "speaker": T_ID,
                                            "addressedTo": ["player"], "kind": "plan", "due": {"day": "tomorrow", "part": "morning"}}], "resolutions": []})
        capture.narrations.append(narration)
        return await real(narration, present, extractor, write, *a, **k)
    capture.narrations = []
    monkeypatch.setattr(ol, "capture_open_ledger", capture)
    return writes, capture


class _RealToolPath:
    """`_drive2` stubs every tool call; this keeps its stub for the rest but runs recordInteraction through the REAL tool (tool_implementations.do_record_interaction), so the hold
    is exercised where the narrator's call lands. Only the engine write under it is stubbed (captured)."""

    def __init__(self, mp, sent: list):
        self._mp, self._sent = mp, sent

    def setattr(self, target, name, value=None, raising=True):
        from src import agent_loop as al
        if target is al and name == "execute_tool_block":
            stub = value

            async def exec_block(block, **kw):
                if block.tool_type == "recordInteraction":
                    from src import tool_implementations as ti
                    return block.tool_type, await ti.do_record_interaction(block.content, owner=kw.get("owner"))
                return await stub(block, **kw)
            value = exec_block
        return self._mp.setattr(target, name, value, raising=raising)

    def __getattr__(self, n):
        return getattr(self._mp, n)


@pytest.fixture
def engine_writes(monkeypatch):
    """What the tool sends with the scene, and every held assurance the gate writes after a passed check."""
    import importlib
    from src import orwell_engine as oe
    try:  # absent before ORW-1313: the test then fails on what reached the engine, not on an import
        spg = importlib.import_module("src.shown_promise_gate")
        spg.reset_for_tests()
    except ImportError:
        spg = None
    scenes, held = [], []

    async def ri(content, with_ids=None, *a, **k):
        scenes.append({"content": content, "with_ids": with_ids, **k})
        return {"eventId": f"e{len(scenes)}"}
    monkeypatch.setattr(oe, "record_interaction", ri)

    async def rha(from_id, kind, with_ids=None, user=None):
        held.append({"from": from_id, "kind": kind, "with": with_ids})
        return {"accepted": True}
    monkeypatch.setattr(oe, "record_held_assurance", rha, raising=False)
    yield scenes, held
    if spg:
        spg.reset_for_tests()


@pytest.fixture
def backfill(monkeypatch):
    """Spy on the voiced-promise back-fill: what it reads and whom it is told to skip."""
    from src import agent_loop as al
    seen: list = []

    async def spy(narration, last_user, house, endpoint_url, model, headers, owner, applied_out=None, skip_by=None):
        seen.append({"narration": narration, "skip_by": set(skip_by or ())})
        return False
    monkeypatch.setattr(al, "_auto_promise", spy)
    return seen


# ---- test 1 ----------------------------------------------------------------------------------------------------------------------------------------------
def test_1_a_plan_in_the_shown_reply_is_one_plan_entry_written_before_the_turn_ends(monkeypatch, ledger):
    writes, capture = ledger
    _on(monkeypatch)
    _rw(monkeypatch, "UNUSED")
    shown, _chunks, _runs = _drive2(monkeypatch, [{"deltas": [PLAN]}], state=STATE, owner="o1313-1")
    assert shown.strip() == PLAN
    assert capture.narrations and capture.narrations[-1].strip() == PLAN, "the ledger read the shown reply"
    plans = [w for w in writes if w.get("kind") == "plan"]
    assert len(plans) == 1, writes
    assert plans[0]["speaker"] == T_ID and plans[0]["addressedTo"] == ["player"] and "coffee" in plans[0]["text"]
    assert "witnesses" not in plans[0], "who heard it is the engine's call (its frozen earshot), never the extractor's"


def test_1b_a_plan_the_check_replaced_is_never_recorded(monkeypatch, ledger):
    writes, capture = ledger
    _on(monkeypatch)
    _rw(monkeypatch, f"{ANA} keeps stirring her tea.")
    shown, _c, _r = _drive2(monkeypatch, [{"deltas": [PLAN + " " + _PHANTOM]}], state=STATE, owner="o1313-1b")
    assert "coffee" not in shown
    assert [w for w in writes if w.get("kind") == "plan"] == []


# ---- test 2 ----------------------------------------------------------------------------------------------------------------------------------------------
def test_2_a_draft_tool_assurance_the_check_replaced_does_not_stand_the_shown_text_back_fill_down(monkeypatch, backfill, engine_writes):
    scenes, held = engine_writes
    _on(monkeypatch)
    _rw(monkeypatch, REWRITE)
    shown, _c, runs = _drive2(_RealToolPath(monkeypatch, scenes), [{"deltas": [VOTE_LINE + " " + _PHANTOM], "calls": RI}, {"deltas": []}], state=STATE, owner="o1313-2")
    assert shown.strip() == REWRITE
    assert scenes, "the narrator's recordInteraction reached the engine"
    assert all("assurance" not in s for s in scenes), "the draft's assurance was held, not sent with the scene"
    assert held == [], "the check replaced the draft: the held assurance is dropped, never written"
    assert backfill, "the voiced-promise back-fill ran on the rewritten turn"
    assert backfill[-1]["narration"].strip() == REWRITE, "it read the shown reply"
    assert T_ID not in backfill[-1]["skip_by"], "the draft's tool assurance was not kept, so the shown promise is re-derived"


def test_2b_on_a_turn_the_check_passed_the_tool_assurance_stands_and_the_back_fill_stays_down(monkeypatch, backfill, engine_writes):
    scenes, held = engine_writes
    _on(monkeypatch)
    _rw(monkeypatch, "UNUSED")
    shown, _c, runs = _drive2(_RealToolPath(monkeypatch, scenes), [{"deltas": [VOTE_LINE], "calls": RI}, {"deltas": []}], state=STATE, owner="o1313-2b")
    assert shown.strip() == VOTE_LINE and scenes
    assert held == [{"from": T_ID, "kind": "vote", "with": [T_ID]}], "the check passed: the held assurance is written once, after the verdict"
    assert backfill and T_ID in backfill[-1]["skip_by"], "no double record of a promise the model already recorded"


def test_2c_with_the_check_off_nothing_is_held_and_the_scene_carries_the_assurance_as_today(monkeypatch, backfill, engine_writes):
    scenes, held = engine_writes
    _on(monkeypatch, on=False)
    shown, _c, _r = _drive2(_RealToolPath(monkeypatch, scenes), [{"deltas": [VOTE_LINE], "calls": RI}, {"deltas": []}], state=STATE, owner="o1313-2c")
    assert scenes and scenes[0].get("assurance") == {"kind": "vote", "from": T_ID}
    assert held == [] and backfill and T_ID in backfill[-1]["skip_by"]

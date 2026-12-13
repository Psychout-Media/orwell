"""ORW-1295 (TC-3.7): a played turn never holds two scene records. Replay: each client message is sent through the pre-narrator slots (reading dispose, plan-commit) and then the REAL
game-turn loop with a scripted narrator, and every write that can record a scene is counted per client message: reading dispose, plan-commit, the narrator's own recordInteraction,
the after-reply scene belt (`_auto_record_scene`), the faithfulness judge's adopt, and the overseer's propose-record. At most one per message. Stubbed model and engine, roles only."""
import asyncio
import importlib
import json

import pytest

from test_one_check_wired import BOARD
from test_orw1290_reading_dispose import read
from test_orw1296_other_recorded import other

importlib.import_module("src.agent_tools")
rd = importlib.import_module("src.reading_dispose")
pc = importlib.import_module("src.plan_commit")
af = importlib.import_module("src.act_first")

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off")]
OR_URL = "https://openrouter.ai/api/v1/chat/completions"
OWNER = "u1295"
A_ID, B_ID = "npc:1", "npc:2"
STATE = dict(BOARD, house=[{"id": A_ID, "name": "Ana Reed", "status": "active"}, {"id": B_ID, "name": "Bo Lane", "status": "active"}],
             whereabouts={"room": "living-room", "present": [{"id": A_ID, "name": "Ana Reed"}], "nearby": []})
SCENE = "Ana Reed laughs and nudges your shoulder, and you trade a long story about the week. "
EXTRACT = json.dumps({"withIds": [A_ID], "kind": "bonding", "content": "The player traded stories with Ana Reed."})
ADOPT_VERDICT = json.dumps({"dimension": "persona", "classification": "open", "lever": "adopt", "rationale": "an open detail the narrator added"})
RI_CALL = [{"name": "recordInteraction", "arguments": json.dumps({"content": "The player and Ana Reed talked.", "withIds": [A_ID], "kind": "bonding"})}]
PLAN = {"withIds": [A_ID], "kind": "bonding", "content": "a scene"}


class Eng:
    """The engine the pre-narrator slots talk to: answers the reads they make; its writes are counted by the Replay."""

    def __init__(self, on_write):
        self.on_write = on_write

    async def get_game_state(self, user=None, **k):
        return dict(STATE)

    async def game_status(self, user=None, **k):
        return {"timeOfDay": "morning", "pending": None, "started": True}

    async def whereabouts(self, user=None, **k):
        return dict(STATE["whereabouts"])

    async def record_interaction(self, content, with_ids=None, user=None, **k):
        return await self.on_write(content, **k)


@pytest.fixture(autouse=True)
def _flags(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    monkeypatch.setenv("ORWELL_READING_CALL", "1")
    monkeypatch.setenv("ORWELL_COMMIT_FROM_PLAN", "1")
    monkeypatch.setenv("ORWELL_FAITHFULNESS_MODE", "off")
    monkeypatch.delenv("ORWELL_GAME_BUILD", raising=False)
    from src import guard_cuts, one_check
    one_check.reset_registry()
    guard_cuts.reset_for_tests()
    af.take_stash(OWNER)
    pc.take_stash(OWNER)
    rd.other_recorded(OWNER)
    rd._RECORDED_MESSAGE.clear()
    yield
    one_check.reset_registry()
    guard_cuts.reset_for_tests()


class Replay:
    """Plays messages through the real loop; `writes` is every scene write, tagged by the client message it was made for."""

    def __init__(self, monkeypatch):
        from src import agent_loop as al, fold_ledger as fl, orwell_engine as oe, engine_read_cache as erc
        import src.llm_core as lc
        import src.tool_index as ti
        import src.tool_implementations as tim
        self.mp, self.al = monkeypatch, al
        self.writes: list = []   # (client message id, path, content)
        self.msg = None
        self.rounds: list = []
        self.verdict = None
        self.extract_first: list = []  # replies for the first scene extractions (an empty one makes that belt record nothing)
        monkeypatch.setattr(ti, "get_tool_index", lambda: None)
        monkeypatch.setattr(erc, "peek", lambda name, u, max_age_s=30.0, fields=None: {k: v for k, v in STATE.items() if fields is None or k in fields})
        monkeypatch.setattr(oe, "_RETRY_ATTEMPTS", 0)

        async def rec(content, with_ids=None, *a, **k):  # every engine write of a scene; a fold laid onto an event already written is not a second record
            if not k.get("fold_onto"):
                self.writes.append((self.msg, "engine", content))
            return {"id": f"e{len(self.writes)}", "eventId": f"e{len(self.writes)}"}
        self.eng = Eng(rec)

        async def board(user=None, timeout=None):
            return dict(STATE)
        monkeypatch.setattr(oe, "get_game_state", board)
        monkeypatch.setattr(oe, "game_status", self.eng.game_status)
        monkeypatch.setattr(oe, "whereabouts", self.eng.whereabouts)
        monkeypatch.setattr(oe, "record_interaction", rec)
        real_stage = fl.stage_pending_fold

        def stage(owner_, sid, *a, **k):  # the deferred scene fold: a record unless it rides on the event the display slot wrote
            if not k.get("fold_onto"):
                self.writes.append((self.msg, "staged", k.get("content")))
            return real_stage(owner_, sid, *a, **k)
        monkeypatch.setattr(fl, "stage_pending_fold", stage)

        async def no_settle(*a, **k):
            return False
        monkeypatch.setattr(al, "_settle_pending_fold", no_settle)

        async def stream(candidates, messages, **kw):
            sc = self.rounds.pop(0) if self.rounds else {"deltas": ["Quiet now."]}
            for d in sc.get("deltas", []):
                yield f'data: {json.dumps({"delta": d})}\n\n'
            if sc.get("calls"):
                yield f'data: {json.dumps({"type": "tool_calls", "calls": sc["calls"]})}\n\n'
            yield "data: [DONE]\n\n"
        monkeypatch.setattr(al, "stream_llm_with_fallback", stream)

        async def llm(*a, **k):  # the scene extraction, and the judge when it is asked
            if "faithful" in json.dumps(k.get("messages") or []).lower() and self.verdict:
                return self.verdict
            return self.extract_first.pop(0) if self.extract_first else EXTRACT
        monkeypatch.setattr(lc, "llm_call_async", llm)

        async def exec_block(block, **kw):
            if block.tool_type == "recordInteraction":
                return block.tool_type, await tim.do_record_interaction(block.content, owner=kw.get("owner"))
            return block.tool_type, {"output": "{}", "exit_code": 0}
        monkeypatch.setattr(al, "execute_tool_block", exec_block)

    def pre_slots(self, msg, text, reading=None, plan=None):
        """What the chat route does before the narrator: the reading's disposal, then the plan's commit (the message id rides on both)."""
        loop = asyncio.get_event_loop()
        if reading is not None:
            loop.run_until_complete(rd.dispose_before_narrator(text, OWNER, msg, engine=self.eng, reading=reading))
        if plan is not None:
            async def decide(t, view, **kw):
                return {"scene": dict(plan), "moves": [], "codes": [], "outcome": "planned", "latencyMs": 1.0}
            self.mp.setattr(pc, "decide", decide)
            loop.run_until_complete(pc.commit_before_narrator(text, OWNER, engine=self.eng, call=object(), client_msg_id=msg))

    def send(self, msg, text, rounds, reading=None, plan=None, verdict=None):
        al = self.al
        self.msg = msg
        self.rounds = list(rounds)
        self.verdict = verdict
        self.pre_slots(msg, text, reading, plan)

        async def go():
            async for _ in al.stream_agent_loop(OR_URL, "z-ai/glm-4.7", [{"role": "system", "content": "narrator"}, {"role": "user", "content": text}], max_rounds=3,
                                                game_mode="game", owner=OWNER, session_id="s1295", pinned_tools={"advanceGame"}):
                pass
        asyncio.get_event_loop().run_until_complete(go())

    def per_message(self):
        out: dict = {}
        for msg, path, _c in self.writes:
            out.setdefault(msg, []).append(path)
        return out


def test_a_message_the_reading_recorded_is_recorded_once_through_the_whole_turn(monkeypatch):
    r = Replay(monkeypatch)
    r.send("m1", "I hide Ana's sunglasses in the freezer", [{"deltas": [SCENE]}], reading=read(other(ids=(A_ID,))), plan=PLAN)
    assert r.per_message() == {"m1": ["engine"]}, r.writes


def test_a_message_the_plan_recorded_is_not_recorded_again_by_the_scene_belt(monkeypatch):
    r = Replay(monkeypatch)
    r.send("m1", "I sit with Ana and we talk", [{"deltas": [SCENE]}], plan=PLAN)
    assert r.per_message() == {"m1": ["staged"]}, r.writes


def test_a_message_the_narrator_recorded_is_not_recorded_again_by_the_scene_belt(monkeypatch):
    r = Replay(monkeypatch)
    r.send("m1", "I sit with Ana and we talk", [{"deltas": [SCENE], "calls": RI_CALL}, {"deltas": ["They laugh."]}])
    assert r.per_message() == {"m1": ["engine"]}, r.writes


def test_a_message_nothing_recorded_is_recorded_once_by_the_scene_belt(monkeypatch):
    r = Replay(monkeypatch)
    r.send("m1", "I sit with Ana and we talk", [{"deltas": [SCENE]}])
    assert len(r.per_message().get("m1", [])) == 1, r.writes


def _judge_on(monkeypatch, reply=ADOPT_VERDICT):
    """The faithfulness judge runs for real (active mode) with a stub model that proposes adopting an open-set detail."""
    from src import orwell_cast_authoring as oca
    monkeypatch.setenv("ORWELL_FAITHFULNESS_MODE", "active")

    asked: list = []

    async def resolve(owner, prefix="", fallbacks_key="", temperature=0, **k):
        async def judge(messages):
            asked.append(1)
            return reply
        return judge
    monkeypatch.setattr(oca, "_resolve_llm_fn", resolve)
    from routes import chat_helpers as ch
    monkeypatch.setattr(ch, "_sentence_has_closed_set_claim", lambda text: True)  # the judge wakes on a board claim too, not only on an engaged scene: it must be asked on a turn that already recorded
    return asked


def test_the_judge_adopting_a_slip_on_a_message_nothing_recorded_is_the_one_record(monkeypatch):
    asked = _judge_on(monkeypatch)
    r = Replay(monkeypatch)
    r.send("m1", "I sit with Ana and we talk", [{"deltas": [SCENE]}])
    assert asked, "the judge ran on this turn"
    assert len(r.per_message().get("m1", [])) == 1, r.writes


def test_the_judge_adopting_a_slip_adds_no_second_record_after_the_narrator_recorded(monkeypatch):
    asked = _judge_on(monkeypatch)
    r = Replay(monkeypatch)
    r.send("m1", "I sit with Ana and we talk", [{"deltas": [SCENE], "calls": RI_CALL}, {"deltas": ["They laugh."]}])
    assert asked, "the judge ran on this turn"
    assert r.per_message() == {"m1": ["engine"]}, r.writes


def test_the_judge_adopting_a_slip_adds_no_second_record_after_the_plan_recorded(monkeypatch):
    asked = _judge_on(monkeypatch)
    r = Replay(monkeypatch)
    r.send("m1", "I sit with Ana and we talk", [{"deltas": [SCENE]}], plan=PLAN)
    assert asked, "the judge ran on this turn"
    assert r.per_message() == {"m1": ["staged"]}, r.writes


def _overseer_on(monkeypatch):
    """An advance-phase board with a social scene on it, the overseer active: its rule table proposes a record when nothing recorded. Returns the proposals it dispatched."""
    monkeypatch.setitem(STATE, "phase", "nominations")
    monkeypatch.setenv("ORWELL_OVERSEER_MODE", "active")
    from src import overseer, agent_loop as al
    from routes import chat_helpers as ch
    monkeypatch.setitem(ch._LAST_MILESTONE_DUE, al._belt_key(OWNER), True)  # a milestone is due and the narrator did not advance: the stall junction where the overseer acts
    monkeypatch.setattr(al, "_schedule_owns_advance", lambda: False)  # the stall ladder (and the overseer in it) runs only when the schedule does not own the advance
    seen: list = []   # (lever, applied) for each lever the overseer itself dispatched (the belt's own gap-repair log line is not the overseer)
    real = overseer.dispatch_lever

    def spy(verdict, actions):
        out = real(verdict, actions)
        if verdict.lever == "propose-record":
            seen.append(("propose-record", bool(out and out.get("applied"))))
        return out
    monkeypatch.setattr(overseer, "dispatch_lever", spy)
    return seen


def test_the_overseer_proposing_a_record_on_a_message_nothing_recorded_is_the_one_record(monkeypatch):
    seen = _overseer_on(monkeypatch)
    r = Replay(monkeypatch)
    r.send("m1", "I sit with Ana and we talk", [{"deltas": [SCENE]}])
    assert seen, "the overseer proposed a record"
    assert len(r.per_message().get("m1", [])) == 1, (r.writes, seen)


def test_the_overseer_proposes_no_record_for_a_message_the_narrator_recorded(monkeypatch):
    seen = _overseer_on(monkeypatch)
    r = Replay(monkeypatch)
    r.send("m1", "I sit with Ana and we talk", [{"deltas": [SCENE], "calls": RI_CALL}, {"deltas": ["They laugh."]}])
    assert not seen, "the rule table stands down on a recorded scene (its own signal), so there is no proposal to skip"
    assert r.per_message() == {"m1": ["engine"]}, (r.writes, seen)


def test_the_judge_adopting_a_slip_adds_no_second_record_after_the_overseer_recorded(monkeypatch):
    seen = _overseer_on(monkeypatch)
    asked = _judge_on(monkeypatch)
    r = Replay(monkeypatch)
    r.extract_first = ["", "", ""]  # the extractions of the three belts before the scene belt come back empty, so the overseer's proposal is the one that records
    r.send("m1", "I sit with Ana and we talk", [{"deltas": [SCENE]}])
    assert seen and asked, "the overseer proposed a record and the judge ran"
    assert len(r.per_message().get("m1", [])) == 1, (r.writes, seen)


def _ev(tool, output="", exit_code=0):
    return {"round": 1, "tool": tool, "command": "{}", "output": output, "exit_code": exit_code}


def test_only_a_scene_write_that_landed_counts_as_the_messages_record():
    from src import agent_loop as al
    f = al._turn_scene_already_recorded
    assert f([_ev("recordInteraction")]) and f([_ev("makeDeal")])
    assert not f([_ev("surfaceInformationTo")]), "a knowledge-only call writes no scene"
    assert not f([_ev("makeDeal", output='{"held": true}')]), "a refused deal wrote no scene"
    assert not f([_ev("recordInteraction", output='{"error": "x"}')])
    assert not f([_ev("recordInteraction", exit_code=1)])
    assert f([], belt_recorded=True) and not f([])


def test_the_judge_adopting_a_slip_adds_no_second_record_after_the_reading_recorded(monkeypatch):
    asked = _judge_on(monkeypatch)
    r = Replay(monkeypatch)
    r.send("m1", "I hide Ana's sunglasses in the freezer", [{"deltas": [SCENE]}], reading=read(other(ids=(A_ID,))))
    assert asked, "the judge ran on this turn"
    assert r.per_message() == {"m1": ["engine"]}, r.writes

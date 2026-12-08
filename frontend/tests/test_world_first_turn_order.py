"""World first, slice S2 (ORW-1247 / TC-2.1): settle first, call settleWorld once right before the briefing, carry the snapshot id.

The two new engine calls (`settleWorld`, `turnFacts`) are stubbed at the `orwell_engine` client boundary, so this slice is testable alone. The real-loop test against the real engine is in
test_world_first_turn_order_real_loop.py (skipped until the engine call exists). Invented names only; no model is called."""
import asyncio
import importlib
import inspect

import pytest

settings = importlib.import_module("src.settings")
oe = importlib.import_module("src.orwell_engine")
ch = importlib.import_module("routes.chat_helpers")
al = importlib.import_module("src.agent_loop")
pd = importlib.import_module("src.predisplay_check")
wft = importlib.import_module("src.world_first_turn")
ledger = importlib.import_module("src.orwell_sync_ledger")

OWNER = "wf-s2-owner"
SID = "sess-wf-s2"


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "0")  # ORW-1247: unset is ON now; these cases test the setting off
    monkeypatch.delenv("ORWELL_FLAGS_OFF", raising=False)
    ch._GAME_WAS_ACTIVE.clear()
    ch._SESSION_GAME_FRAMED.clear()
    monkeypatch.setattr(importlib.import_module("src.zero_clocks"), "zero_clocks_on", lambda: False)  # the fixture must not depend on the machine's own setting
    importlib.import_module("src.reading_turn").put(OWNER, "m", {"outcome": "read"})  # ORW-1553: toolless follows this turn's reading; these frames are of a read turn
    oe._DEAL_PITCH.clear()  # ORW-1291: another file's reading turn for the same user must not leave `dealPitch` on the fixed request fixture
    wft.clear(SID, OWNER)
    yield
    wft.clear(SID, OWNER)
    oe._DEAL_PITCH.clear()


class Engine:
    """A stubbed engine client. `log` is the ordered list of (call, detail). The board changes when settle_world runs: Ida Vance is in the player's room before it and gone after (a tick moved her)."""

    def __init__(self, monkeypatch, *, settle=True, facts=True):
        self.log = []
        self.settled = False
        self.prompt_kwargs = []
        self.settle_ok = settle
        self.facts_ok = facts

        async def get_game_state(user=None, timeout=None, **_):
            self.log.append(("get_game_state", "after-settle" if self.settled else "before-settle"))
            here = [] if self.settled else [{"id": "npc:ida", "name": "Ida Vance"}]
            return {"started": True, "moment": "social", "beatSeq": 5, "whereabouts": {"room": "kitchen", "present": here}, "asleep": []}

        async def get_moment_prompt(moment=None, user=None, timeout=None, brief=None, **kw):
            self.log.append(("get_moment_prompt", dict(kw)))
            self.prompt_kwargs.append(dict(kw))
            return {"systemPrompt": "GM"}

        async def settle_world(message_id, user=None, world_first=True, timeout=None):
            self.log.append(("settle_world", message_id))
            if not self.settle_ok:
                raise RuntimeError("engine busy")
            self.settled = True
            return {"snapshotId": "6:" + message_id, "minutes": 5, "deferredApplied": 0}

        async def turn_facts(snapshot_id, user=None, timeout=None):
            self.log.append(("turn_facts", snapshot_id))
            if not self.facts_ok:
                return None
            return {"snapshotId": snapshot_id, "room": "kitchen", "here": [], "awake": [], "asleep": [], "partOfDay": "morning", "mustVoice": [{"id": "npc:ida", "kind": "departure"}]}

        async def note_message(message_id, user=None, with_ids=None, world_first=False):
            self.log.append(("note_message", {"id": message_id, "with_ids": list(with_ids or []), "world_first": world_first}))
            return {"accepted": True, "beatSeq": 6}

        monkeypatch.setattr(oe, "get_game_state", get_game_state)
        monkeypatch.setattr(oe, "get_moment_prompt", get_moment_prompt)
        monkeypatch.setattr(oe, "settle_world", settle_world, raising=False)
        monkeypatch.setattr(oe, "turn_facts", turn_facts, raising=False)
        monkeypatch.setattr(oe, "note_message", note_message)

    def names(self):
        return [c for c, _ in self.log]


def _sid():
    return (wft.facts_for_owner(OWNER) or {}).get("snapshotId")


def _frame(**kw):
    return _run(ch.apply_game_framing([], OWNER, False, session_id=SID, **kw))


# ── setting OFF: byte-identical to main ───────────────────────────────────────────────────────────────────────────

def test_off_turn_makes_exactly_main_engine_calls_and_never_settles(monkeypatch):
    eng = Engine(monkeypatch)
    _frame(player_msg="hi", world_first_message_id="m1")  # even a stray id is ignored with the setting off
    assert "settle_world" not in eng.names() and "turn_facts" not in eng.names()
    assert eng.prompt_kwargs == [{}], "the moment prompt is requested with no world-first argument"
    assert _sid() is None


def test_off_assembled_prompt_and_requests_equal_the_fixed_fixture(monkeypatch):
    sent = []

    async def fake_call(name, args, user=None, timeout=None):
        sent.append((name, dict(args)))
        return {}

    monkeypatch.setattr(oe, "_call", fake_call)
    _run(oe.get_moment_prompt("social", user="u"))
    _run(oe.get_moment_prompt("social", user="u", world_first=False, snapshot_id="6:m1"))
    _run(oe.note_message("m1", user="u"))
    assert sent == [("getMomentPrompt", {"moment": "social"}), ("getMomentPrompt", {"moment": "social"}), ("noteMessage", {"messageId": "m1", "bedTrades": True})]


def test_off_the_message_is_announced_with_no_fold_settle_before_it(monkeypatch):
    order = []

    async def fake_note(client_msg_id, user, session_id=None, tether_ids=None):
        order.append("note")

    async def fake_settle(owner, session_id):
        order.append("settle")
        return False

    monkeypatch.setattr(ch, "note_player_message", fake_note)
    monkeypatch.setattr(al, "_settle_pending_fold", fake_settle)
    src = inspect.getsource(ch.build_chat_context)
    # off branch: the exact main call, no keyword added
    assert "            await note_player_message(client_msg_id, user, session_id)\n" in src
    assert src.index("if _wf_on():") < src.index("announce_message_settling_fold_first(")
    assert order == []


# ── setting ON ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_on_settle_runs_once_after_the_pre_narrator_writes_right_before_the_briefing_and_the_prompt_carries_the_id(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    eng = Engine(monkeypatch)
    briefing_boards = []
    real_frame_briefing = ch.frame_briefing

    def spy_briefing(user, game_state):
        briefing_boards.append([p.get("name") for p in game_state["whereabouts"]["present"]])
        eng.log.append(("frame_briefing", None))
        return real_frame_briefing(user, game_state)

    monkeypatch.setattr(ch, "frame_briefing", spy_briefing)
    _frame(player_msg="hi", world_first_message_id="m1")
    names = eng.names()
    assert names.count("settle_world") == 1
    assert names.index("settle_world") < names.index("frame_briefing") < names.index("get_moment_prompt")
    # the board is read again after the settle, so the briefing is built from the settled world (TC-2.1 crit 1: the tick that moved Ida Vance out shows in THIS turn)
    assert briefing_boards == [[]]
    assert eng.prompt_kwargs == [{"world_first": True, "snapshot_id": "6:m1", "prose_toolless": True}]
    assert _sid() == "6:m1" and True


def test_on_the_prompt_and_the_check_use_the_same_snapshot_id(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    eng = Engine(monkeypatch)
    _frame(player_msg="hi", world_first_message_id="m2")
    asked = [d for c, d in eng.log if c == "turn_facts"]
    assert asked == ["6:m2"] and eng.prompt_kwargs[0]["snapshot_id"] == "6:m2"
    assert wft.facts_for_owner(OWNER)["snapshotId"] == eng.prompt_kwargs[0]["snapshot_id"]


def test_on_a_failed_settle_leaves_the_turn_as_without_the_setting_except_the_opt_in(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    eng = Engine(monkeypatch, settle=False)
    _frame(player_msg="hi", world_first_message_id="m3")
    assert eng.prompt_kwargs == [{"world_first": True, "prose_toolless": True}], "no snapshot id is sent when there is none"
    assert _sid() is None and wft.facts_for_owner(OWNER) is None
    assert eng.names().count("get_game_state") == 1, "no re-read when nothing settled"


def test_on_a_turn_with_no_announced_message_never_reads_the_last_turns_snapshot(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    eng = Engine(monkeypatch)
    _frame(player_msg="hi", world_first_message_id="m1")
    assert _sid() == "6:m1"
    _frame(player_msg="vote beat")  # a vote-beat turn: no message announced
    assert _sid() is None and wft.facts_for_owner(OWNER) is None
    assert eng.names().count("settle_world") == 1


def test_on_a_retried_message_id_asks_the_engine_with_the_same_id(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    eng = Engine(monkeypatch)
    _frame(player_msg="hi", world_first_message_id="m9")
    _frame(player_msg="hi", world_first_message_id="m9")
    assert [d for c, d in eng.log if c == "settle_world"] == ["m9", "m9"]


def test_on_the_staged_fold_commits_before_the_message_is_announced_and_its_tether_is_kept(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    eng = Engine(monkeypatch)
    fl = importlib.import_module("src.fold_ledger")
    queue = ["npc:ida"]
    monkeypatch.setattr(fl, "pending_fold_with_ids", lambda user, sid: list(queue))

    async def fake_settle(owner, session_id):
        eng.log.append(("settle_fold", session_id))
        queue.clear()  # settling empties the queue
        return True

    monkeypatch.setattr(al, "_settle_pending_fold", fake_settle)
    mid = _run(ch.announce_message_settling_fold_first("m4", OWNER, SID))
    assert mid == "m4"
    assert eng.names() == ["settle_fold", "note_message"], "ledger order: last turn's fold, then this message"
    assert eng.log[1][1] == {"id": "m4", "with_ids": ["npc:ida"], "world_first": True}


def test_on_a_failing_fold_settle_never_blocks_the_message(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    eng = Engine(monkeypatch)

    async def boom(owner, session_id):
        raise RuntimeError("stuck")

    monkeypatch.setattr(al, "_settle_pending_fold", boom)
    assert _run(ch.announce_message_settling_fold_first("m5", OWNER, SID)) == "m5"
    assert "note_message" in eng.names()


def test_the_agent_loop_settle_stays_and_finds_an_empty_queue():
    src = inspect.getsource(al._stream_agent_loop_impl)
    assert "await _settle_pending_fold(owner, session_id)" in src


# ── the reply check and the judge read the same facts ─────────────────────────────────────────────────────────────

BOARD = {"whereabouts": {"room": "kitchen", "present": [{"id": "npc:ida", "name": "Ida Vance"}, {"id": "npc:wren", "name": "Wren Alder"}]},
         "asleep": [{"id": "npc:bo", "name": "Bo Kestrel"}, {"id": "npc:tal", "name": "Tal Moss"}]}


def _drift_counts():
    return dict(wft.SETTLE_STATS["drift"])


@pytest.fixture
def _drift_clean():
    wft.SETTLE_STATS["drift"].clear()
    wft._DRIFT_SEEN.clear()
    yield
    wft.SETTLE_STATS["drift"].clear()
    wft._DRIFT_SEEN.clear()


def test_with_turn_facts_fills_a_missing_room_and_never_overrides_a_live_change(_drift_clean):
    same = {"snapshotId": "6:m1", "room": "kitchen", "here": ["npc:ida", "npc:wren"], "asleep": ["npc:bo", "npc:tal"]}  # awake company and whole-house sleepers, as the engine freezes them
    assert pd.with_turn_facts(BOARD, same) == BOARD and _drift_counts() == {}
    # the narrator's own tool moved the player after the freeze: the live room stands (no conflict), and the drift is counted
    moved = {"snapshotId": "6:m1", "room": "living-room", "here": ["npc:wren"], "asleep": []}
    assert pd.with_turn_facts(BOARD, moved) == BOARD and _drift_counts() == {"room": 1}
    # someone walked in through a narrator tool call: live company stands, counted
    other = {"snapshotId": "6:m1", "room": "kitchen", "here": ["npc:wren"], "asleep": ["npc:bo", "npc:tal"]}
    assert pd.with_turn_facts(BOARD, other) == BOARD and _drift_counts() == {"room": 1, "company": 1}
    pd.with_turn_facts(BOARD, other)
    assert _drift_counts() == {"room": 1, "company": 1}, "one count per kind per turn, not per chunk"
    # a board with no room takes the snapshot's, in a NEW dict
    bare = {"whereabouts": {"present": []}}
    out = pd.with_turn_facts(bare, same)
    assert out["whereabouts"]["room"] == "kitchen" and "room" not in bare["whereabouts"]


@pytest.mark.parametrize("facts", [None, "x", {}, {"here": "nope", "asleep": 3}])
def test_with_turn_facts_is_a_noop_on_missing_or_unreadable_facts(facts):
    assert pd.with_turn_facts(BOARD, facts) == BOARD


def test_the_check_reads_the_snapshot_only_under_the_setting(monkeypatch, _drift_clean):
    async def live(owner):
        return dict(BOARD), ""

    monkeypatch.setattr(pd, "_live_state", live)
    wft._FACTS[OWNER] = {"snapshotId": "6:m1", "room": "living-room", "here": ["npc:wren"], "asleep": []}
    _run(pd._usable_state(OWNER))
    assert _drift_counts() == {}, "setting off: a leftover snapshot is never read"
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    state, _ = _run(pd._usable_state(OWNER))
    assert state == BOARD and _drift_counts() == {"room": 1}


def test_the_faithfulness_judge_start_snapshot_reads_the_frozen_room(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    async def gs(owner=None, **_):
        return {"room": "kitchen", "present": [{"id": "npc:ida", "name": "Ida Vance"}, {"id": "npc:wren", "name": "Wren Alder"}], "timeOfDay": "morning"}

    monkeypatch.setattr(oe, "get_game_state", gs)
    before = _run(al._faith_build_start_snapshot(OWNER))
    assert len(before["board"]["present"]) == 2
    wft._FACTS[OWNER] = {"snapshotId": "6:m1", "room": "kitchen", "here": ["npc:wren"], "asleep": []}
    after = _run(al._faith_build_start_snapshot(OWNER))
    assert [p["name"] for p in after["board"]["present"]] == ["Wren Alder"]


# ── the client wrappers and the ledger classification ────────────────────────────────────────────────────────────

def test_wrappers_send_the_documented_requests(monkeypatch):
    sent = []

    async def fake_call(name, args, user=None, timeout=None):
        sent.append((name, dict(args)))
        return {"snapshotId": "6:m1"} if name in ("settleWorld", "turnFacts") else {}

    monkeypatch.setattr(oe, "_call", fake_call)
    _run(oe.settle_world("m1", user="u"))
    assert _run(oe.turn_facts("6:m1", user="u")) == {"snapshotId": "6:m1"}
    _run(oe.get_moment_prompt("social", user="u", world_first=True, snapshot_id="6:m1"))
    _run(oe.get_moment_prompt("social", user="u", world_first=True))
    assert sent == [("settleWorld", {"messageId": "m1", "worldFirst": True}), ("turnFacts", {"snapshotId": "6:m1"}),
                    ("getMomentPrompt", {"moment": "social", "worldFirst": True, "snapshotId": "6:m1"}),
                    ("getMomentPrompt", {"moment": "social", "worldFirst": True})]


def test_turn_facts_returns_none_when_the_engine_no_longer_holds_the_snapshot(monkeypatch):
    async def fake_call(name, args, user=None, timeout=None):
        return None

    monkeypatch.setattr(oe, "_call", fake_call)
    assert _run(oe.turn_facts("6:gone", user="u")) is None


def test_settle_world_is_classified_for_the_sync_ledger_and_clears_a_standing_refusal():
    assert "settleWorld" in ledger.BUMPING_WRITES and "turnFacts" in ledger.NON_BUMPING_WRITES
    assert "settleWorld" in oe._MUTATING_OK_CLEARS


def test_stats_report_settle_latency_percentiles(monkeypatch):
    monkeypatch.setitem(wft.SETTLE_STATS, "ms", [10.0, 20.0, 30.0, 40.0, 500.0])
    st = wft.stats()
    assert st["settleMsP50"] == 30.0 and st["settleMsP90"] == 500.0


@pytest.mark.parametrize("reason", ["no-game", "not-opted-in"])
def test_an_empty_snapshot_id_is_no_snapshot_this_turn(monkeypatch, reason):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    eng = Engine(monkeypatch)

    async def empty(message_id, user=None, world_first=True, timeout=None):
        return {"snapshotId": "", "minutes": 0, "deferredApplied": 0, "reason": reason}

    monkeypatch.setattr(oe, "settle_world", empty)
    _frame(player_msg="hi", world_first_message_id="m7")
    assert eng.prompt_kwargs == [{"world_first": True, "prose_toolless": True}]
    assert _sid() is None and "turn_facts" not in eng.names()


SLEEPER_BOARD = {"whereabouts": {"room": "bedroom-a", "present": [{"id": "npc:ida", "name": "Ida Vance"}, {"id": "npc:bo", "name": "Bo Kestrel"}]},
                 "asleep": [{"id": "npc:bo", "name": "Bo Kestrel"}]}
SLEEPER_FACTS = {"snapshotId": "6:m1", "room": "bedroom-a", "here": ["npc:ida"], "asleep": ["npc:bo"], "awake": ["npc:ida"], "partOfDay": "night", "mustVoice": []}


def test_a_sleeper_in_the_room_is_no_drift_and_the_judge_picture_keeps_them_marked_asleep(monkeypatch, _drift_clean):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    assert pd.with_turn_facts(SLEEPER_BOARD, SLEEPER_FACTS, OWNER) == SLEEPER_BOARD
    assert _drift_counts() == {}, "awake against awake and asleep against asleep: nothing differs"

    async def gs(owner=None, **_):
        return {"room": "bedroom-a", "present": SLEEPER_BOARD["whereabouts"]["present"], "asleep": SLEEPER_BOARD["asleep"], "timeOfDay": "night"}

    monkeypatch.setattr(oe, "get_game_state", gs)
    wft._FACTS[OWNER] = SLEEPER_FACTS
    snap = _run(al._faith_build_start_snapshot(OWNER))
    people = {p["name"]: p.get("asleep", False) for p in snap["board"]["present"]}
    assert people == {"Ida Vance": False, "Bo Kestrel": True}


def test_a_reply_naming_the_sleeper_as_asleep_is_not_flagged(monkeypatch, _drift_clean):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    state = pd.with_turn_facts(SLEEPER_BOARD, SLEEPER_FACTS, OWNER)
    facts = pd.find_conflicts("Bo Kestrel is asleep in the next bed, breathing slowly.", state, zero_clocks=False, owner=OWNER)
    assert facts == []
    assert _drift_counts() == {}


def test_the_judge_start_snapshot_ignores_a_leftover_snapshot_with_the_setting_off(monkeypatch):
    async def gs(owner=None, **_):
        return {"room": "kitchen", "present": [{"id": "npc:ida", "name": "Ida Vance"}, {"id": "npc:wren", "name": "Wren Alder"}], "timeOfDay": "morning"}

    monkeypatch.setattr(oe, "get_game_state", gs)
    wft._FACTS[OWNER] = {"snapshotId": "6:m1", "room": "kitchen", "here": ["npc:wren"], "asleep": []}
    snap = _run(al._faith_build_start_snapshot(OWNER))
    assert len(snap["board"]["present"]) == 2


def test_every_turn_of_the_owner_clears_the_facts_and_the_cap_evicts_the_oldest(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    Engine(monkeypatch)
    wft._FACTS[OWNER] = {"snapshotId": "old"}
    _frame(player_msg="casting line")  # no message announced
    assert wft.facts_for_owner(OWNER) is None
    d = {str(i): i for i in range(wft._MAX + 1)}
    wft._bounded(d)
    assert len(d) == wft._MAX and "0" not in d and str(wft._MAX) in d


# ORW-1443 (S2): a settle that fails once is asked again for the same message; a landed-but-late first call returns the same id.
def test_on_a_settle_that_fails_once_is_asked_again_and_the_turn_gets_the_id(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    eng = Engine(monkeypatch)
    real = oe.settle_world
    calls = []

    async def flaky(message_id, user=None, world_first=True, timeout=None):
        calls.append(message_id)
        if len(calls) == 1:
            await real(message_id, user=user)  # the engine DID settle, the answer was lost (a timeout)
            raise asyncio.TimeoutError()
        return await real(message_id, user=user)

    monkeypatch.setattr(oe, "settle_world", flaky, raising=False)
    before = dict(wft.SETTLE_STATS)
    _frame(player_msg="hi", world_first_message_id="m7")
    assert calls == ["m7", "m7"], "one retry, same message id"
    assert eng.prompt_kwargs[0]["snapshot_id"] == "6:m7" and _sid() == "6:m7"
    assert wft.SETTLE_STATS["failed"] == before["failed"], "a recovered settle is not a failure"


def test_on_a_settle_that_fails_twice_gives_up_after_one_retry(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    eng = Engine(monkeypatch, settle=False)
    before = wft.SETTLE_STATS["failed"]
    _frame(player_msg="hi", world_first_message_id="m8")
    assert [d for c, d in eng.log if c == "settle_world"] == ["m8", "m8"]
    assert _sid() is None and eng.prompt_kwargs == [{"world_first": True, "prose_toolless": True}]
    assert wft.SETTLE_STATS["failed"] == before + 1

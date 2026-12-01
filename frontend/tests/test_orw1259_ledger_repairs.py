"""ORW-1259 review-W repairs: the ledger's characters equal the characters the player did not get (multi-chunk withhold, flush drop, scene remainder); save-time lines land in the SAME turn's row
(real order: stream, row, save); two sessions of one account never share ledger context; a new cut inside an already-ledgered function is caught; the round-text rebuild is exact.
Roles only; invented lines."""
import ast
import asyncio
import importlib
import json
import pathlib
import re

import pytest

from routes import chat_helpers
from src import guard_cuts

al = importlib.import_module("src.agent_loop")
_FE_DIR = pathlib.Path(__file__).resolve().parent.parent



def _load_o408():
    import importlib.util
    spec = importlib.util.spec_from_file_location("o408_for_1259", _FE_DIR / "tests" / "test_orw408_sentence_rewrite.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


o408 = _load_o408()
pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off")]
_OWNER = "orw1259r"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch, tmp_path):
    from src import orwell_sync_ledger as led
    monkeypatch.setattr(led, "LEDGER_PATH", tmp_path / "orwell_sync_ledger.json")
    monkeypatch.setenv("ORWELL_PREDISPLAY_REWRITE", "1")
    guard_cuts.reset_for_tests()
    led.clear(_OWNER)
    yield
    guard_cuts.reset_for_tests()


def _with_session(monkeypatch, session):
    real = al.stream_agent_loop

    def wrapped(*a, **k):
        k.setdefault("session_id", session)
        return real(*a, **k)
    monkeypatch.setattr(al, "stream_agent_loop", wrapped)


def _total_chars():
    return sum(v["chars"] for v in guard_cuts.ledger_snapshot(_OWNER).values())


# ── H1: the ledger's characters equal the characters the player did not get ──────────────────────────────────────── #

def test_a_multi_chunk_withhold_is_one_line_and_the_total_equals_what_was_not_shown(monkeypatch, caplog):
    import logging
    caplog.set_level(logging.INFO)
    more = "A second tail sentence follows here. And a third one closes it. "
    sent = [o408.CLEAN_A, o408.BAD, o408.TAIL, more]
    emitted, cont, stored, _ = o408._drive(monkeypatch, rounds_scripts=[{"deltas": sent}], redo="", owner=_OWNER)
    removed = len("".join(sent)) - len(emitted)
    snap = guard_cuts.ledger_snapshot(_OWNER)
    assert snap["predisplay-withhold"]["cuts"] == 1
    assert _total_chars() == removed, (snap, removed)
    lines = [r.getMessage() for r in caplog.records if " rule=predisplay-withhold " in r.getMessage()]
    assert len(lines) == 1 and "rewrite=no" in lines[0]


def test_a_withhold_followed_by_a_redo_is_marked_as_a_rewrite(monkeypatch):
    sent = [o408.CLEAN_A, o408.BAD, o408.TAIL]
    o408._drive(monkeypatch, rounds_scripts=[{"deltas": sent}], redo=o408.REDO.strip(), owner=_OWNER)
    assert guard_cuts.ledger_snapshot(_OWNER)["predisplay-withhold"]["chars"] == len("".join(sent)) - len(o408.CLEAN_A.rstrip())  # everything after the shown first sentence, its held space included


def test_the_flush_drop_of_a_final_unterminated_sentence_is_ledgered(monkeypatch):
    final = 'Sleeper Role says, "Morning, everyone."'
    sent = [o408.CLEAN_A, final]
    emitted, *_ = o408._drive(monkeypatch, rounds_scripts=[{"deltas": sent}], redo="", owner=_OWNER)
    assert "Sleeper Role" not in emitted
    snap = guard_cuts.ledger_snapshot(_OWNER)
    assert sum(v["chars"] for r, v in snap.items() if r in ("predisplay-drop", "predisplay-withhold")) == len("".join(sent)) - len(emitted), snap


def test_the_scene_breakers_later_chunks_are_one_line_and_the_total_equals_what_was_not_shown(monkeypatch):
    async def breaker(user, text):
        if "PHANTOM" in text:
            chat_helpers._record_guard_cut("scene-breaker", text, user)   # what the real breaker does for the chunk that fires it
            return "directive"
        return None
    monkeypatch.setattr(chat_helpers, "screen_streamed_scene_break", breaker)
    sent = [o408.CLEAN_A, "PHANTOM result is in, so the room cheers. ", "Later chunk one is long enough to count. ", "Later chunk two as well, and more. "]
    emitted, *_ = o408._drive(monkeypatch, rounds_scripts=[{"deltas": sent}], redo="", owner=_OWNER)
    assert "PHANTOM" not in emitted
    snap = guard_cuts.ledger_snapshot(_OWNER)
    assert snap["scene-breaker-remainder"]["cuts"] == 1
    assert _total_chars() == len("".join(sent)) - len(emitted), (snap, emitted)


def test_a_replacement_line_is_ledgered_with_zero_characters():
    guard_cuts.record_cut("cutaway-line", "", _OWNER, chars=0)
    assert guard_cuts.ledger_snapshot(_OWNER)["cutaway-line"] == {"cuts": 1, "chars": 0}


# ── H2: save-time lines land in the SAME turn's row (the real order: stream, row, save) ───────────────────────────── #

class _Sess:
    model = "m"
    endpoint_url = "u"

    def __init__(self):
        self.history = []

    def add_message(self, m):
        self.history.append(m)


class _SM:
    def save_sessions(self):
        pass


def test_a_save_time_mismatch_lands_in_the_row_of_the_turn_that_made_it(monkeypatch):
    from src import orwell_sync_ledger as led
    _with_session(monkeypatch, "sess-a")
    emitted, *_ = o408._drive(monkeypatch, rounds_scripts=[{"deltas": [o408.CLEAN_A + "A door opens. "]}], redo="", owner=_OWNER)
    rows = led.get_recent(_OWNER)
    assert len(rows) == 1 and "round-text-mismatch" not in rows[0].get("cutLedger", {})
    # the save, after the row: round texts that disagree with the stored text
    sess = _Sess()
    chat_helpers.save_assistant_response(
        sess, _SM(), "sess-a", "The kettle boils.\n\nA door opens.",
        {"round_texts": ["The kettle boils. A rival is out.", "A door opens."], "tool_events": [{"round": 1, "tool": "getGameState", "exit_code": 0, "output": "{}"}]},
        game=True, incognito=True, owner=_OWNER)
    # the next turn's row must NOT carry it
    emitted, *_ = o408._drive(monkeypatch, rounds_scripts=[{"deltas": ["Quiet falls. "]}], redo="", owner=_OWNER)
    rows = led.get_recent(_OWNER)
    assert len(rows) == 2
    assert rows[0]["cutLedger"]["round-text-mismatch"]["cuts"] == 1
    assert "round-text-mismatch" not in rows[1].get("cutLedger", {})


def test_a_save_split_lands_in_the_same_turns_row(monkeypatch):
    from src import orwell_sync_ledger as led
    _with_session(monkeypatch, "sess-b")
    o408._drive(monkeypatch, rounds_scripts=[{"deltas": [o408.CLEAN_A]}], redo="", owner=_OWNER)
    sess = _Sess()
    chat_helpers.save_assistant_response(sess, _SM(), "sess-b", "<think>planning the beat</think>The kitchen is quiet.", {}, game=True, incognito=True, owner=_OWNER)
    row = led.get_recent(_OWNER)[0]
    assert row["cutLedger"]["save-think-block"]["cuts"] == 1


def test_a_stopped_partial_save_is_ledgered(monkeypatch):
    sess = _Sess()
    chat_helpers.save_stopped_partial(sess, _SM(), "<think>half a plan", {"stopped": True}, game=True, incognito=True, owner=_OWNER, session_id="sess-c")
    assert any(r.startswith("save-stopped-partial-split") for r in guard_cuts.ledger_snapshot(_OWNER))


# ── M3: two sessions of one account never share context; the map is bounded ───────────────────────────────────────── #

def test_two_interleaved_sessions_keep_their_own_round_and_turn(caplog):
    import logging
    caplog.set_level(logging.INFO)

    async def turn(session, rnd, tid, n):
        guard_cuts.set_turn_context(_OWNER, turn_id=tid, round_no=rnd, session=session)
        for _ in range(n):
            await asyncio.sleep(0)
            guard_cuts.record_cut("zero-clock", "x" * 10, _OWNER)     # no session passed: the task's own context decides
    async def both():
        await asyncio.gather(turn("sa", 2, "t11", 3), turn("sb", 5, "t22", 3))
    asyncio.new_event_loop().run_until_complete(both())
    lines = [r.getMessage() for r in caplog.records if " rule=zero-clock " in r.getMessage()]
    assert sum(1 for x in lines if "round=2 id=t11" in x) == 3 and sum(1 for x in lines if "round=5 id=t22" in x) == 3
    assert guard_cuts.take_ledger(_OWNER, "sa")["zero-clock"]["cuts"] == 3
    assert guard_cuts.take_ledger(_OWNER, "sb")["zero-clock"]["cuts"] == 3


def test_the_ledger_map_is_bounded_and_idle_sessions_go(monkeypatch):
    for i in range(guard_cuts._MAX_SESSIONS + 50):
        guard_cuts.set_turn_context(_OWNER, turn_id="t1", round_no=1, session=f"s{i}")
        guard_cuts.record_cut("zero-clock", "x", _OWNER, session=f"s{i}")
    assert len(guard_cuts._ledger_touch) <= guard_cuts._MAX_SESSIONS + 1
    t = {"now": 0.0}
    monkeypatch.setattr(guard_cuts.time, "monotonic", lambda: t["now"])
    guard_cuts.reset_for_tests()
    guard_cuts.set_turn_context(_OWNER, turn_id="t1", session="old")
    t["now"] = guard_cuts._IDLE_S + 10
    guard_cuts.set_turn_context(_OWNER, turn_id="t2", session="new")
    assert guard_cuts._lkey(_OWNER, "old") not in guard_cuts._turn_ctx


# ── M1: a new cut inside an already-ledgered function is caught ───────────────────────────────────────────────────── #

_FILES = ("src/agent_loop.py", "routes/chat_helpers.py", "src/speaker_turns.py", "src/orwell_comp_repeat.py", "src/predisplay_check.py")
_LEDGER = {"record_cut", "_record_guard_cut", "_note_cut", "_record_inline_drops", "_record_replay_drop", "record_save_cut", "record_round_text_mismatch", "_ledger_save_split"}
_MIRRORS_AND_SCREENS = {
    "_mirror_wall_drop", "_apply_mirror_ops", "_mirror_confession_replace", "_mirror_placeholder_cut", "strip_refusals", "strip_fourth_wall", "strip_leading_recital", "cut_repeats",
    "screen_role_claims_ex", "split_at_first_conflict", "split_at_wall_drop", "_orphan_continuation_split", "screen_presence_wall", "screen_knowledge_wall", "screen_headcount_wall",
    "screen_invented_confession", "screen_tell_faithfulness", "screen_streamed_scene_break", "screen_streamed_outcome",
}
_CUT_NAME = re.compile(r"^_?(drop_|strip_|withhold_|scrub_)")
# Functions where the helper calls outnumber the ledger calls, with the exact number allowed. A change to a number is a new cut (or a removed one) to be reviewed on purpose.
_ALLOWED = {
    ("src/agent_loop.py", "_withhold_leading_refusal"): 2,          # strip_refusals + the mirror of its cut; one ledger line per removed sentence
    ("src/agent_loop.py", "_screen_reply_chunk"): 2,                # delegates to the two functions above and below
    ("src/agent_loop.py", "_strip_pregame_context"): 2,             # prompt context, not reply text
    ("src/agent_loop.py", "_presence_wall_guard"): 2,               # delegates to chat_helpers.screen_presence_wall, which records
    ("src/agent_loop.py", "_headcount_wall_guard"): 1,              # delegates to chat_helpers.screen_headcount_wall, which records
    ("src/agent_loop.py", "_persisted_round_text"): 1,              # closes a partial think tag in the stored round text (markup, not reply words)
    ("src/agent_loop.py", "_apply_mirror_ops"): 1,                  # mirrors cuts the callers recorded
    ("src/agent_loop.py", "_oc_pipeline"): 3,                       # ORW-1249: the rewrite through the same helpers; the scrubs and guards record inside themselves
    ("src/agent_loop.py", "_realign"): 1,                           # introduced by the hold (ORW-1235, #3573, via audit/chunkinvariant): `_HeldReply._realign` calls strip_ungrounded_closed_set, the held-text twin of the route's S2a excision. It DOES remove a sentence (an ungrounded closed-set claim), so this allowance is a known unledgered cut, not a harmless one; slice S9 ledgers it. The test was already red on the base
    ("src/agent_loop.py", "_guard_stream_chunk"): 2,                # delegates to _emit_guarded_scene, which records
    ("src/agent_loop.py", "_stream_agent_loop_impl"): 29,           # the stream loop: leak scrubs record inside their own functions; mirrors follow recorded cuts; see test_the_stream_loops_cut_sites
    ("routes/chat_helpers.py", "_aside_claim_contradicts_board"): 1,  # a predicate
    ("routes/chat_helpers.py", "_narration_claims_outcome"): 1,     # a predicate
    ("routes/chat_helpers.py", "screen_role_claims"): 1,            # wrapper of screen_role_claims_ex (the caller records the units)
    ("routes/chat_helpers.py", "apply_game_framing"): 2,            # prompt framing
    ("routes/chat_helpers.py", "player_visible_history"): 1,        # the reload view of already-saved rows
    ("src/orwell_comp_repeat.py", "screen"): 1,                     # the caller records each sentence
}


def _tree(path):
    return ast.parse((_FE_DIR / path).read_text())


def _all_functions():
    for f in _FILES:
        for fn in ast.walk(_tree(f)):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                yield f, fn


def _helper_names():
    names = set(_MIRRORS_AND_SCREENS)
    for _f, fn in _all_functions():
        if _CUT_NAME.search(fn.name):
            names.add(fn.name)          # derived from the modules: every function named like a cutting helper
    return names


def _call_names(fn):
    for n in ast.walk(fn):
        if isinstance(n, ast.Call):
            x = n.func
            yield x.attr if isinstance(x, ast.Attribute) else getattr(x, "id", "")


def test_helper_calls_never_outnumber_ledger_calls_beyond_the_listed_allowance():
    helpers = _helper_names()
    assert {"drop_conflicting_sentences", "drop_early_claim_sentences", "_scrub_game_leak"} <= helpers
    over = {}
    for f, fn in _all_functions():
        calls = list(_call_names(fn))
        h, l = sum(1 for c in calls if c in helpers), sum(1 for c in calls if c in _LEDGER)
        if h > l:
            over[(f, fn.name)] = h
    # the pre-display flush drop is a helper call too: its function must carry its own ledger call
    assert over == _ALLOWED, (sorted(set(over.items()) ^ set(_ALLOWED.items())))


def test_the_stream_loops_cut_sites_are_ledgered_one_for_one():
    """Inside `_stream_agent_loop_impl` every site that removes text names its rule: the ledger calls that must be there, by rule name."""
    src = (_FE_DIR / "src/agent_loop.py").read_text()
    for rule in ("orphan-continuation", "predisplay-withhold", "predisplay-drop", "scene-breaker-remainder"):
        assert f'record_cut("{rule}"' in src, rule
    # no new `drop_conflicting_sentences` call without a ledger call beside it
    fn = next(f for _f, f in _all_functions() if f.name == "_stream_agent_loop_impl")
    assert sum(1 for c in _call_names(fn) if c == "drop_conflicting_sentences") <= sum(1 for n in ast.walk(fn) if isinstance(n, ast.Constant) and n.value == "predisplay-drop")


def test_pre_emission_outcome_guard_drops_are_each_ledgered():
    """A new `continue` that drops a sentence inside the guard must come with a ledger call: the continues that are not cuts are pinned."""
    fn = next(f for _f, f in _all_functions() if f.name == "_pre_emission_outcome_guard")
    continues = sum(1 for n in ast.walk(fn) if isinstance(n, ast.Continue))
    ledger = sum(1 for c in _call_names(fn) if c in _LEDGER)
    NOT_CUTS = 2   # the held blank line left by a held sentence; a part with nothing in it
    assert continues <= ledger + NOT_CUTS, (continues, ledger)


# ── M2: the rebuild is exact, or the turn is not rebuilt ──────────────────────────────────────────────────────────── #

def _reload_join(rounds):
    return "\n\n".join(t.strip() for t in rounds if isinstance(t, str) and t.strip())


def test_a_rebuilt_round_text_joins_to_the_stored_text_character_for_character_around_an_aside():
    stored = "The kettle boils.\n\n((note: hi.)) A door opens."
    rounds = ["The kettle boils. ((note: hi.)) A door opens. A rival is out."]
    rebuilt = chat_helpers._rebuild_round_texts(stored, rounds)
    assert _reload_join(rebuilt) == stored


def test_an_inexact_shape_is_not_rebuilt_and_only_logged():
    rounds = ["One two. A rival is out.", "Three four."]
    md = {"round_texts": list(rounds), "tool_events": [{"round": 1}]}
    chat_helpers._reconcile_round_texts(md, "One two.  Three four.", _OWNER, "s")   # two spaces where a reload would put a blank line: cannot be had exactly
    assert md["round_texts"] == rounds                                                # not rebuilt
    assert guard_cuts.ledger_snapshot(_OWNER)["round-text-mismatch"]["cuts"] == 1     # logged and counted


def test_an_exact_shape_is_rebuilt_across_rounds():
    md = {"round_texts": ["One two. A rival is out.", "Three four."], "tool_events": [{"round": 1}]}
    chat_helpers._reconcile_round_texts(md, "One two.\n\nThree four.", _OWNER, "s")
    assert md["round_texts"] == ["One two.", "Three four."]

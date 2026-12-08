"""ORW-1259 (R5-2, R5-3, R5-5): every cut leaves one ledger line and one count; the stored text and the round texts agree; the casting producer's voice is not a leak.
Roles only; invented lines. The ledger line carries a rule name and numbers, never reply text."""
import ast
import asyncio
import importlib
import logging
import pathlib
import re

import pytest

from routes import chat_helpers
from src import guard_cuts

al = importlib.import_module("src.agent_loop")
_ROOT = pathlib.Path(__file__).resolve().parent.parent
_OWNER = "u-orw1259"


@pytest.fixture(autouse=True)
def _fresh():
    guard_cuts.reset_for_tests()
    al._TURN_IS_CASTING.set(False)
    yield
    guard_cuts.reset_for_tests()
    al._TURN_IS_CASTING.set(False)


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _ledger_lines(caplog):
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith(guard_cuts.LEDGER_PREFIX + " ")]


# ── R5-2: each rule, driven with its invented tripping sentence, writes exactly one ledger line and one count ──────── #

def _leak_scrub():
    al._scrub_game_leak("The HOH smiles. You call advanceGame now.", record_owner=_OWNER, game=True)


def _inline_planning():
    al._scrub_inline_planning_leak("I need to ground myself in the actual game state before I say anything else. The room falls quiet.",
                                   reasoning_empty=True, at_bubble_start=True, record_owner=_OWNER)


def _zero_clock():
    _run(al._pre_emission_outcome_guard("By the time the toast ended it was a quarter past eight.", _OWNER))


def _fourth_wall():
    t = "As an AI, I cannot do that. The kitchen is quiet."
    al._strip_fourth_wall(_OWNER, 1, t, t, "", True)


def _refusal():
    t = "I can't assist with that request. Dana waves."
    al._withhold_leading_refusal(_OWNER, 1, t, t, "")


def _recital():
    t = "As requested, the pool lights go out."
    al._strip_leading_recital(_OWNER, 1, t, t, "")


def _seam():
    from src.speaker_turns import TAG_RE, TurnSeam, split_parts
    seam = TurnSeam()
    pre = ('The kitchen smells of toast.\n\n@[Ava Ray] - "Morning. Did you sleep?" She slides a mug across.\n\n'
           '@[Ben Cole] - "Not really." He rubs his eyes. "The walls are thin."\n\nSunlight crawls over the counter.')
    post = "".join(p for p in split_parts(pre) if not (TAG_RE.search(p) and "Ben Cole" in p))   # a guard cut the sentence that carries the tag
    al._turn_seam_apply(seam, pre, post, pre, _OWNER)


_RULES = [
    ("leak-scrub", _leak_scrub),
    ("inline-planning", _inline_planning),
    ("zero-clock", _zero_clock),
    ("fourth-wall", _fourth_wall),
    ("refusal", _refusal),
    ("recital", _recital),
    ("speaker-turn-seam", _seam),
]


@pytest.mark.parametrize("rule,drive", _RULES, ids=[r for r, _ in _RULES])
@pytest.mark.usefixtures("engine_contradicts_zero_clock")
def test_each_cutting_rule_writes_one_ledger_line_and_one_count(rule, drive, caplog):
    caplog.set_level(logging.INFO)
    drive()
    lines = [x for x in _ledger_lines(caplog) if f" rule={rule} " in x]
    assert len(lines) == 1, (rule, _ledger_lines(caplog))
    assert re.search(r"chars=\d+ round=\S+ id=\S+ rewrite=(yes|no)$", lines[0])
    snap = guard_cuts.ledger_snapshot(_OWNER)
    assert snap[rule]["cuts"] == 1 and snap[rule]["chars"] > 0
    assert guard_cuts.take_ledger(_OWNER)[rule]["cuts"] == 1      # the turn row takes the counts once
    assert guard_cuts.take_ledger(_OWNER) == {}


def test_a_ledger_line_never_holds_reply_text(caplog):
    caplog.set_level(logging.INFO)
    _leak_scrub()
    _zero_clock()
    joined = " ".join(_ledger_lines(caplog)).lower()
    assert "advancegame" not in joined and "quarter past" not in joined and "toast" not in joined


def test_the_ledger_line_names_the_round_and_the_turn(caplog):
    caplog.set_level(logging.INFO)
    guard_cuts.set_turn_context(_OWNER, turn_id="t7", round_no=3)
    guard_cuts.record_cut("zero-clock", "x" * 40, _OWNER, rewrite=True)
    (line,) = _ledger_lines(caplog)
    assert "round=3" in line and "id=t7" in line and "rewrite=yes" in line and "chars=40" in line


def test_logging_cannot_raise_into_the_reply_path(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("log down")
    monkeypatch.setattr(guard_cuts.logger, "warning", boom)
    guard_cuts.record_cut("zero-clock", "abc", _OWNER)       # no exception
    guard_cuts.record_round_text_mismatch(_OWNER, 3, 5, "m1")


# ── source-level: every call site of the low-level cut helpers calls the ledger; a new one without it fails here ──────── #

_SITE_FILES = ("src/agent_loop.py", "routes/chat_helpers.py", "src/speaker_turns.py", "src/orwell_comp_repeat.py", "routes/chat_routes.py")
_LEDGER_CALLS = {"record_cut", "_record_guard_cut", "_note_cut", "_record_inline_drops", "_record_replay_drop", "record_round_text_mismatch"}
# the low-level helpers that remove, withhold, replace or mirror a removal of reply text
_CUT_HELPERS = {
    "_mirror_wall_drop", "_apply_mirror_ops", "_mirror_confession_replace", "_mirror_placeholder_cut", "strip_refusals", "strip_fourth_wall",
    "strip_leading_recital", "cut_repeats", "screen_role_claims_ex", "drop_wrong_tally_sentences", "drop_early_claim_sentences", "_orphan_continuation_split",
    "split_at_first_conflict", "split_at_wall_drop", "_scrub_game_leak", "_scrub_inline_planning_leak", "screen_presence_wall", "screen_knowledge_wall",
    "screen_headcount_wall", "screen_invented_confession", "screen_tell_faithfulness", "screen_streamed_scene_break", "screen_streamed_outcome",
}
# every function that calls one of them, and who writes the ledger line when it does not itself ("" = itself)
_CALL_SITES = {
    ("src/agent_loop.py", "_withhold_leading_refusal"): "",
    ("src/agent_loop.py", "_strip_fourth_wall"): "",
    ("src/agent_loop.py", "_strip_leading_recital"): "",
    ("src/agent_loop.py", "_strip_unknown_speaker"): "",
    ("src/agent_loop.py", "_pre_emission_outcome_guard"): "",
    ("src/agent_loop.py", "_confession_guard"): "",
    ("src/agent_loop.py", "_knowledge_wall_guard"): "",
    ("src/agent_loop.py", "_emit_guarded_scene"): "",
    ("src/agent_loop.py", "_stream_agent_loop_impl"): "",
    ("src/agent_loop.py", "_oc_pipeline"): ("src/agent_loop.py", "_scrub_game_leak"),   # ORW-1249: the rewrite goes through the same helpers; the scrubs record inside themselves (record_owner)
    ("routes/chat_helpers.py", "screen_streamed_scene_break"): "",
    ("src/agent_loop.py", "_presence_wall_guard"): ("routes/chat_helpers.py", "screen_presence_wall"),
    ("src/agent_loop.py", "_headcount_wall_guard"): ("routes/chat_helpers.py", "screen_headcount_wall"),
    ("src/agent_loop.py", "_apply_mirror_ops"): ("src/agent_loop.py", "_stream_agent_loop_impl"),   # mirrors a cut the caller recorded
    ("routes/chat_helpers.py", "screen_role_claims"): ("src/agent_loop.py", "_emit_guarded_scene"),
    ("src/orwell_comp_repeat.py", "screen"): ("src/agent_loop.py", "_emit_guarded_scene"),
}


def _functions(path):
    tree = ast.parse((_ROOT / path).read_text())
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node


def _calls(node):
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            f = n.func
            yield f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else "")


def _has_ledger(path, name):
    return any(fn.name == name and _LEDGER_CALLS & set(_calls(fn)) for fn in _functions(path))


def test_the_set_of_call_sites_of_the_cut_helpers_is_pinned():
    found = {(f, fn.name) for f in _SITE_FILES for fn in _functions(f) if _CUT_HELPERS & set(_calls(fn))}
    assert found == set(_CALL_SITES), ("a new call site of a cut helper (add the ledger call, then list it here):", sorted(found ^ set(_CALL_SITES)))


def test_every_call_site_of_a_cut_helper_reaches_a_ledger_call():
    for (f, name), via in _CALL_SITES.items():
        target = (f, name) if via == "" else via
        assert _has_ledger(*target), f"{f}:{name} cuts or mirrors a cut and neither it nor {target} calls the ledger"


def test_the_ledger_entry_points_all_end_in_one_function():
    """`_record_guard_cut` (chat_helpers), `_record_inline_drops` and `_record_replay_drop` (agent_loop) are thin wrappers of `guard_cuts.record_cut`."""
    for f, name in (("routes/chat_helpers.py", "_record_guard_cut"), ("src/agent_loop.py", "_record_inline_drops"), ("src/agent_loop.py", "_record_replay_drop")):
        fn = next(x for x in _functions(f) if x.name == name)
        assert "record_cut" in set(_calls(fn)), (f, name)


# ── R5-5: the casting producer's voice ────────────────────────────────────────────────────────────────────────────── #

_PRODUCER = [
    "Let me record that properly: a woman with a line she will not cross.",
    "Let me note the decision you just made, and we go on.",
    "Let me check the board for a second, then we go on.",
    "I'll record this for the file, and we move on.",
]


@pytest.mark.parametrize("line", _PRODUCER)
def test_the_producers_operator_verb_lines_survive_a_casting_turn_and_are_counted(line, caplog):
    caplog.set_level(logging.INFO)
    al._TURN_IS_CASTING.set(True)
    text = line + " Tell me about the first house you lived in."
    assert al._scrub_game_leak(text, record_owner=_OWNER, game=True) == text
    assert guard_cuts.would_snapshot().get("leak-scrub-operator-verb-casting") == 1
    assert "leak-scrub" not in guard_cuts.snapshot()
    assert any("rule=leak-scrub-operator-verb-casting" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("line", _PRODUCER)
def test_the_same_lines_are_still_dropped_on_a_game_narration_turn(line):
    al._TURN_IS_CASTING.set(False)
    text = line + " The kettle boils."
    out = al._scrub_game_leak(text, record_owner=_OWNER, game=True)
    assert out != text
    assert guard_cuts.snapshot()["leak-scrub"]["cuts"] >= 1
    assert "leak-scrub-operator-verb-casting" not in guard_cuts.would_snapshot()


def test_the_other_leak_rules_still_act_on_a_casting_turn():
    al._TURN_IS_CASTING.set(True)
    assert al._scrub_game_leak("The HOH smiles. You call advanceGame now.", game=True) == "The HOH smiles."


def test_ordinary_chat_is_unchanged_by_the_casting_flag():
    al._TURN_IS_CASTING.set(True)
    line = "Let me record that properly: a woman with a line she will not cross."
    assert al._scrub_game_leak(line) == al._scrub_game_leak(line, game=False)
    assert al._scrub_game_leak(line) == ""


# ── R5-3: two stores of one reply ─────────────────────────────────────────────────────────────────────────────────── #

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


def _save(full, rounds, tool_events=True, **kw):
    sess = _Sess()
    metrics = {"round_texts": rounds}
    if tool_events:
        metrics["tool_events"] = [{"round": 1, "tool": "getGameState", "exit_code": 0, "output": "{}"}]
    chat_helpers.save_assistant_response(sess, _SM(), "s1", full, metrics, game=True, incognito=True, owner=_OWNER, **kw)
    return sess.history[-1]


def test_a_matching_pair_is_untouched_and_not_counted():
    msg = _save("The kettle boils.\n\nA door opens.", ["The kettle boils.", "A door opens."])
    assert msg.metadata["round_texts"] == ["The kettle boils.", "A door opens."]
    assert guard_cuts.ledger_snapshot(_OWNER) == {}


def test_a_forced_mismatch_is_repaired_and_counted(caplog):
    caplog.set_level(logging.INFO)
    sent = "The kettle boils.\n\nA door opens."
    msg = _save(sent, ["The kettle boils. The contestant is out by a mile.", "A door opens."])
    assert msg.content == sent
    got = chat_helpers._round_join_norm(msg.metadata["round_texts"])
    assert got == " ".join(sent.split())                       # a reload shows what the player saw
    assert len(msg.metadata["round_texts"]) == 2                # the round indexes tool events point at stay
    assert guard_cuts.ledger_snapshot(_OWNER)["round-text-mismatch"]["cuts"] == 1
    (line,) = [x for x in _ledger_lines(caplog) if "rule=round-text-mismatch" in x]
    assert re.search(r"stored=\d+ rounds=\d+", line) and "contestant" not in line


def test_stored_text_no_round_holds_is_put_back_in_the_rounds():
    msg = _save("The kettle boils.\n\nA door opens.", ["The kettle boils.", ""])
    assert chat_helpers._round_join_norm(msg.metadata["round_texts"]) == "The kettle boils. A door opens."


def test_a_turn_without_tool_events_is_not_checked():
    msg = _save("The kettle boils.", ["something else"], tool_events=False)
    assert msg.metadata["round_texts"] == ["something else"]
    assert guard_cuts.ledger_snapshot(_OWNER) == {}


def test_comp_repeat_cut_reaches_the_round_text(monkeypatch):
    """R6: the comp-repeat screen overwrote `screened`, so the mirror pair never held the cut sentence and the raw round buffer (the source of round_texts) kept it."""
    cut = "The competition ended exactly as it did before."
    keep_a, keep_b = "The kettle boils.", "A door opens."
    raw = f"{keep_a} {cut} {keep_b}"
    from src import orwell_comp_repeat as cr

    def stub(owner, text):
        return text.replace(cut + " ", ""), [("verbatim", cut)]
    monkeypatch.setattr(cr, "screen", stub)

    async def no_break(user, text):
        return None
    monkeypatch.setattr(chat_helpers, "screen_streamed_scene_break", no_break)
    g = _run(al._emit_guarded_scene(raw, _OWNER, scene_broken=False, emitted_visible=False, cutaway_emitted=False))
    assert cut not in g.text                                  # live
    round_response = al._apply_mirror_ops(raw, al._scene_ops(raw, g))
    assert cut not in round_response                           # stored round text equals the live text
    assert " ".join(round_response.split()) == " ".join(g.text.split())
    assert guard_cuts.snapshot()["comp-repeat"]["cuts"] == 1


# ── the season accuracy report reads the ledger: per session, cuts by rule (count and characters) and round-text mismatches ── #

def test_the_accuracy_report_carries_cuts_by_rule_and_round_text_mismatches(tmp_path, monkeypatch):
    ledger = importlib.import_module("src.orwell_sync_ledger")
    monkeypatch.setattr(ledger, "LEDGER_PATH", tmp_path / "orwell_sync_ledger.json")
    monkeypatch.setenv("ORWELL_TTFW_FILE", str(tmp_path / "ttfw.jsonl"))
    ledger.clear("p")
    guard_cuts.record_cut("zero-clock", "x" * 30, "p", session="s1")
    guard_cuts.record_cut("zero-clock", "x" * 20, "p", session="s1")
    guard_cuts.record_cut("chyron-rail", "x" * 10, "p", session="s1")
    guard_cuts.record_round_text_mismatch("p", 100, 140, "m1", "s1")
    ledger.record_turn("p", session="s1")
    guard_cuts.record_cut("zero-clock", "x" * 5, "p", session="s2")
    ledger.record_turn("p", session="s2")
    r1 = ledger.accuracy_report("p", "s1")
    assert r1["cutLedgerByRule"] == {"chyron-rail": {"cuts": 1, "chars": 10}, "zero-clock": {"cuts": 2, "chars": 50}}
    assert r1["roundTextMismatches"] == 1
    r2 = ledger.accuracy_report("p", "s2")
    assert r2["cutLedgerByRule"] == {"zero-clock": {"cuts": 1, "chars": 5}} and r2["roundTextMismatches"] == 0

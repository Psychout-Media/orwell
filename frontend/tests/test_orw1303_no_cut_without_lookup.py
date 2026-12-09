"""ORW-1303 (TC-4.3, acceptance 2): a keyword match only nominates a sentence; the engine answers; only a yes removes text.

Static test over the streamed-reply screen in `src/agent_loop.py`. Every `_guard_cuts.record_cut(<rule>, ...)` call is classified:

* ENGINE_ANSWERED: a game-fact rule. Its cut must sit directly under `if not await chat_helpers.screen_streamed_*(owner, part)`, the screen that asks the
  engine's state and returns False (cut) only for a contradiction. A regex alone can never reach these cuts.
* OTHER: a cut that is not a game-fact claim (stitching, voice and structure rules, out-of-character scrubs) or a family that does not yet read the engine
  (listed so the list can only shrink). A new rule name that is in neither list fails here, so whoever adds a cut has to say which kind it is.
"""
import ast
import os

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "agent_loop.py")

ENGINE_ANSWERED = {
    "zero-clock", "outcome-guard", "evicted-placement", "nominee-status", "met-everyone",
    "unbacked-morning", "unbacked-sleep", "house-awake", "clock-claim",
}
# Not answered by an engine lookup at the cut. Shrink-only: remove a name when its rule moves to a screen, never add one to get a cut through.
OTHER = {
    "replay-round", "replay-prefix", "recital", "refusal", "fourth-wall", "inline-planning", "leak-scrub", "ooc-note", "ooc-note-edge", "aside-screen",
    "cutaway-line", "announcement-hold", "announcement-tail", "speaker-turn-seam", "scene-breaker-remainder", "predisplay-withhold", "predisplay-drop",
    "orphan-continuation", "realign-excision", "check-plain-line",
    "role-claim", "invented-confession", "tell-faithfulness", "knowledge-wall", "player-voice", "comp-repeat", "player-fall",
    "unknown-speaker",  # ORW-1558: a speaker who does not exist: answered by the engine's cast read inside `cast_speaker_guard` (who exists, not a game-fact claim)
    "repeated-voice",  # ORW-1151: not a game-fact claim: the houseguest's own earlier words, read from the voice log
}


def _cuts():
    src = open(SRC, encoding="utf-8").read()
    tree = ast.parse(src)
    parent = {c: n for n in ast.walk(tree) for c in ast.iter_child_nodes(n)}
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", "")) == "record_cut" and n.args \
                and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
            test = None
            a = parent.get(n)
            while a is not None and not isinstance(a, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if isinstance(a, ast.If):
                    test = a.test
                    break
                a = parent.get(a)
            yield n.args[0].value, n.lineno, test, src


def _is_engine_screen(test) -> bool:
    if not (isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not) and isinstance(test.operand, ast.Await)):
        return False
    call = test.operand.value
    return isinstance(call, ast.Call) and getattr(call.func, "attr", "").startswith("screen_streamed_")


def test_every_game_fact_cut_is_under_an_engine_screen_never_a_bare_pattern():
    bad = [f"agent_loop.py:{line} {rule}" for rule, line, test, _ in _cuts() if rule in ENGINE_ANSWERED and not _is_engine_screen(test)]
    assert not bad, "a game-fact cut must be `if not await chat_helpers.screen_streamed_*(...)` (the engine answers; only a yes cuts): " + ", ".join(bad)


def test_every_engine_answered_rule_still_has_its_cut_site():
    seen = {rule for rule, _, _, _ in _cuts()}
    assert ENGINE_ANSWERED <= seen, "a rule listed as engine-answered has no cut site: " + ", ".join(sorted(ENGINE_ANSWERED - seen))


def test_a_new_cut_rule_must_be_classified_and_the_other_list_only_shrinks():
    seen = {rule for rule, _, _, _ in _cuts()}
    unknown = sorted(seen - ENGINE_ANSWERED - OTHER)
    assert not unknown, "a new record_cut rule must be added to ENGINE_ANSWERED (behind an engine screen) or, with a reason, to OTHER: " + ", ".join(unknown)
    gone = sorted(OTHER - seen)
    assert not gone, "these rules no longer cut anywhere; delete them from OTHER (the list only shrinks): " + ", ".join(gone)


def test_the_hard_drop_rail_is_gone():
    assert "chyron-rail" not in {rule for rule, _, _, _ in _cuts()}
    assert "_sentence_has_chyron_covered_claim(part)" not in open(SRC, encoding="utf-8").read().split("record_cut(\"outcome-guard\"")[0][-600:]

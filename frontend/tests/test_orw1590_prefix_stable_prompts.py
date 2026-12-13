"""ORW-1590: the faithfulness check and the day condenser put their FIXED instructions first and the
per-call material last, so a provider's prefix cache can hit across calls."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src import orwell_day_condense as dc
from src.faithfulness import FaithfulnessJudge


def _common_prefix(a: str, b: str) -> str:
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return a[:n]


def test_faithfulness_prompt_fixed_rules_precede_all_per_call_material():
    j = FaithfulnessJudge(lambda p: "")
    p1 = j.build_prompt("narration one", {"board": {"week": 1}, "time": {"partOfDay": "night"}}, "in-game")
    p2 = j.build_prompt("another narration entirely", {"board": {"week": 4}}, "casting")
    shared = _common_prefix(p1, p2)
    # every fixed instruction (the rules, the classes, the levers, the JSON contract) sits inside the shared prefix
    for fixed in ("NARRATION-FAITHFULNESS judge", "classification: one of", "lever: one of",
                  "You may NEVER change a closed-set OUTCOME", "Reply with ONE JSON object"):
        assert fixed in shared, fixed
    # the per-call parts all come after it
    # (the shared prefix may run a few chars into the SETTING line, whose label is itself fixed)
    assert shared.index("Reply with ONE JSON object") < p1.index("SETTING:")
    for varying in ("dimension: one of", "NARRATION:", "PROJECTION:"):
        assert p1.index(varying) >= len(shared), varying
    assert p1.index("SETTING:") < p1.index("NARRATION:") < p1.index("PROJECTION:")
    assert p1.endswith(p1.split("PROJECTION:\n", 1)[1])


def test_faithfulness_prompt_same_context_differs_only_after_the_narration_marker():
    j = FaithfulnessJudge(lambda p: "")
    proj = {"board": {"week": 1}, "time": {"partOfDay": "night"}}
    p1 = j.build_prompt("narration one", proj, "in-game")
    p2 = j.build_prompt("narration two", proj, "in-game")
    assert len(_common_prefix(p1, p2)) >= p1.index("NARRATION:\n")


def _sys(msgs):
    assert [m["role"] for m in msgs] == ["system", "user"]
    return msgs[0]["content"]


def test_day_condenser_system_messages_carry_nothing_per_call():
    # different day, part, total, words, text: the system message must be byte-identical
    assert _sys(dc._day_messages(1, "text a", 120)) == _sys(dc._day_messages(7, "text b", 400))
    assert _sys(dc._chunk_messages(1, 1, 3, "a", 100)) == _sys(dc._chunk_messages(5, 2, 4, "b", 250))
    assert _sys(dc._merge_messages(1, ["a"], 100)) == _sys(dc._merge_messages(9, ["b", "c"], 300))
    assert _sys(dc._week_messages(1, 5, [(1, "a")])) == _sys(dc._week_messages(6, 10, [(6, "b")]))


def test_day_condenser_user_message_puts_the_budget_after_the_changing_text():
    m = dc._day_messages(3, "UNIQUE-DAY-TEXT", 150)[1]["content"]
    assert m.index("UNIQUE-DAY-TEXT") < m.index("150 words")
    c = dc._chunk_messages(3, 1, 2, "UNIQUE-PART", 90)[1]["content"]
    assert c.index("UNIQUE-PART") < c.index("90 words")
    g = dc._merge_messages(3, ["UNIQUE-NOTE"], 80)[1]["content"]
    assert g.index("UNIQUE-NOTE") < g.index("80 words")
    w = dc._week_messages(1, 5, [(1, "UNIQUE-WEEK")])[1]["content"]
    assert w.index("UNIQUE-WEEK") < w.index(f"{dc.WEEK_WORDS} words")

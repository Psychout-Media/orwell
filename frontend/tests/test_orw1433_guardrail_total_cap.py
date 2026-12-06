"""ORW-1433 (ADR 0011): ONE per-turn cap on the TOTAL soft guardrail re-prompts. A stub model whose rounds are planning-only (so the blank-turn guard re-prompts it) is
cut off once the total budget is spent; the turn then finishes normally and the player still gets a reply. Stubbed model, no network, roles only."""
import pytest

from tests.test_orw408_sentence_rewrite import _drive  # reuse the real-loop driver

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off")]

PROMISE = "Let me check the logs"
FINAL = "The kitchen is quiet. Someone laughs."


def _nudged_rounds(chunks):
    return sum(1 for c in chunks if c.startswith("data: ") and '"agent_step"' in c)


def _scripts():
    return [{"deltas": [PROMISE]}, {"deltas": [PROMISE]}, {"deltas": [PROMISE]}, {"deltas": [FINAL]}]


def test_constant_is_a_small_named_total():
    from src import agent_loop as al
    assert 1 < al._MAX_GUARDRAIL_REPROMPTS_PER_TURN <= 8


def test_budget_available_the_blank_turn_guard_re_prompts_once(monkeypatch):
    extra = {}
    emitted, _, _, n_rounds = _drive(monkeypatch, rounds_scripts=_scripts(), extra=extra, owner="orw1433-a")
    assert _nudged_rounds(extra["chunks"]) == 1 and n_rounds == 2
    assert emitted.strip(), "the double-blank fallback still delivers a reply"


def test_budget_spent_skips_the_re_prompt_ends_the_turn_and_still_delivers_a_reply(monkeypatch):
    from src import agent_loop as al
    monkeypatch.setattr(al, "_MAX_GUARDRAIL_REPROMPTS_PER_TURN", 0)
    extra = {}
    emitted, _, _, n_rounds = _drive(monkeypatch, rounds_scripts=_scripts(), extra=extra, owner="orw1433-b")
    assert _nudged_rounds(extra["chunks"]) == 0, "no re-prompt past the cap"
    assert n_rounds == 1, "no further model round: the turn finishes on what it has"
    assert emitted.strip(), "the player's reply is still delivered"
    assert "[DONE]" in "".join(extra["chunks"])


def test_budget_of_one_still_allows_the_single_re_prompt(monkeypatch):
    from src import agent_loop as al
    monkeypatch.setattr(al, "_MAX_GUARDRAIL_REPROMPTS_PER_TURN", 1)
    extra = {}
    _, _, _, n_rounds = _drive(monkeypatch, rounds_scripts=_scripts(), extra=extra, owner="orw1433-c")
    assert _nudged_rounds(extra["chunks"]) == 1 and n_rounds == 2

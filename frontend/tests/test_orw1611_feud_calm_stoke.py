"""ORW-1611 slice 2 (ORW-48): the player calms or stokes a feud in chat, in words, never a card or button.

The scene back-fill (`_auto_record_scene`, 0055) catches it when the narrator under-calls: the extraction model is
told that talking one of a quarreling pair down (or egging them on) is a third-party read (`aboutEdges`: the one
spoken to about the other), and the validated descriptor reaches `recordInteraction`. The model proposes the shape;
the engine keeps the amount (ADR 0005). No phrase list reads the player's intent. Roles only.
"""

import asyncio
import importlib

al = importlib.import_module("src.agent_loop")
orwell_engine = importlib.import_module("src.orwell_engine")
llm_core = importlib.import_module("src.llm_core")

HOUSE = [{"id": "npc:3", "name": "Houseguest A"}, {"id": "npc:7", "name": "Houseguest B"}]


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


def test_the_extraction_names_calming_or_stoking_a_quarrel_as_a_third_party_read():
    ins = al._SCENE_EXTRACT_INSTRUCTIONS
    assert "keep quarreling" in ins and "talks them down" in ins and "takes their side" in ins
    # a rule, not a sample: no example line for the model to copy (the 11-17 short-list rule)
    tail = ins[ins.index("ORW-1611"):ins.index("Propose only")]
    assert "e.g." not in tail and "for example" not in tail.lower() and "such as" not in tail.lower()


def test_a_calming_word_to_one_of_a_feuding_pair_records_a_descriptor_on_the_pair_edge(monkeypatch):
    seen, recorded = [], []

    async def fake_llm(*a, **k):
        seen.append(repr(a) + repr(k))
        return ('{"withIds":["npc:3"],"kind":"bonding",'
                '"content":"The player told npc:3 the two of them need to drop the dishes thing.",'
                '"consequence":{"aboutEdges":[{"holder":"npc:3","about":"npc:7","direction":"warmer","emphasis":"notable"}],'
                '"rationale":"talked npc:3 down from the quarrel with npc:7"}}')

    async def fake_record(content, with_ids=None, kind=None, consequence=None,
                          expected_beat_seq=None, idempotency_key=None, felt_minutes=None, user=None):
        recorded.append({"with_ids": with_ids, "kind": kind, "consequence": consequence})
        return {"ok": True}

    monkeypatch.setattr(llm_core, "llm_call_async", fake_llm)
    monkeypatch.setattr(orwell_engine, "record_interaction", fake_record)
    out = _run(al._auto_record_scene("Houseguest A shrugs and says fine, no more about the dishes.",
                                     "you two need to drop the dishes thing", HOUSE, "url", "m", {}, "owner"))
    assert out is True
    assert any("keep quarreling" in s for s in seen), "the extraction call carries the quarrel rule"
    assert len(recorded) == 1
    assert recorded[0]["consequence"]["aboutEdges"] == [
        {"holder": "npc:3", "about": "npc:7", "direction": "warmer", "emphasis": "notable"}]


# ── review of #4334 ──

def test_the_extraction_names_exactly_the_engines_side_taking_directions():
    """The engine's side-taking reaction keys on exact direction strings (`takesSide` in src/engine/choreFeud.ts); the rule names those values, not 'a cooling direction'."""
    import pathlib
    import re
    src = (pathlib.Path(__file__).resolve().parents[2] / "src" / "engine" / "choreFeud.ts").read_text()
    body = src[src.index("export function takesSide"):]
    body = body[:body.index("}")]
    sides = set(re.findall(r'direction === "([a-z-]+)"', body))
    assert sides == {"cooler", "less-trust", "more-threatened", "less-aligned"}
    ins = al._SCENE_EXTRACT_INSTRUCTIONS
    tail = ins[ins.index("ORW-1611"):ins.index("Propose only")]
    side_clause = tail[tail.index("takes their side"):]
    # review of #4373: the feud's heat reads only affinity and threat, so the rule offers only the side-taking directions that move one of them (cooler, more-threatened); the engine still
    # treats the other two as taking a side if they come, but the prompt does not steer a calming or stoking pitch into directions that leave the feud's step unchanged
    for d in ("cooler", "more-threatened"):
        assert d in sides and d in side_clause, d
    for d in ("less-trust", "less-aligned", "more-trust", "more-aligned"):
        assert d not in tail[tail.index("talks them down"):], d


def test_a_third_party_read_alone_is_reason_enough_to_add_consequence():
    """The `consequence` omission rule (only when different houseguests move differently) must not suppress a calming word that moves only the listener's read of the other."""
    ins = al._SCENE_EXTRACT_INSTRUCTIONS
    rule = ins[ins.index("Add `consequence` ONLY when"):ins.index("Use `aboutEdges` SPECIFICALLY")]
    assert "aboutEdges" in rule and "otherwise omit it" in rule
    assert rule.index("aboutEdges") < rule.index("otherwise omit it")

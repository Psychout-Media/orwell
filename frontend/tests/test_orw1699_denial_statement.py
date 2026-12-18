"""ORW-1699: the player's DENIAL of a claim about themself rides the existing statement door of the scene belt: `{to, denies: true, kind?}`. The validator keeps it only for a houseguest in the scene
with an optional closed claim word, never with `retracts`/`tellsAbout`/`about`; the engine wrapper forwards only that shape; the extraction prompt states the rule with no samples. Roles only."""
import asyncio
import importlib

al = importlib.import_module("src.agent_loop")
oe = importlib.import_module("src.orwell_engine")
SCENE, ROSTER = ["npc:1", "npc:2"], ["npc:1", "npc:2", "npc:3"]


def test_denial_needs_a_listener_in_the_scene_and_an_optional_closed_kind():
    assert al._validate_statement({"to": "npc:1", "denies": True}, SCENE, ROSTER) == {"to": "npc:1", "denies": True}
    assert al._validate_statement({"to": "npc:1", "denies": True, "kind": "going-after"}, SCENE, ROSTER) == {"to": "npc:1", "denies": True, "kind": "going-after"}
    assert al._validate_statement({"to": "npc:3", "denies": True}, SCENE, ROSTER) is None  # not in the scene
    assert al._validate_statement({"to": "npc:1", "denies": True, "kind": "a made-up word"}, SCENE, ROSTER) is None
    assert al._validate_statement({"to": "npc:1", "denies": False}, SCENE, ROSTER) is None


def test_denial_never_rides_with_the_other_forms_and_carries_no_subject():
    assert al._validate_statement({"to": "npc:1", "denies": True, "retracts": True}, SCENE, ROSTER) is None
    assert al._validate_statement({"to": "npc:1", "denies": True, "tellsAbout": "npc:3"}, SCENE, ROSTER) is None
    assert al._validate_statement({"to": "npc:1", "denies": True, "about": "npc:3", "claimId": "claim:1"}, SCENE, ROSTER) == {"to": "npc:1", "denies": True}


def test_wrapper_forwards_only_the_well_formed_denial(monkeypatch):
    seen = []

    async def fake_call(name, args=None, user=None, timeout=None):
        seen.append(args)
        return {"eventId": "e"}

    monkeypatch.setattr(oe, "_call", fake_call)
    run = lambda st: asyncio.run(oe.record_interaction("c", with_ids=["npc:1"], statement=st))
    run({"to": "npc:1", "denies": True, "kind": "lying-about", "claimId": "claim:1"}); run({"to": "npc:1", "denies": True}); run({"to": "", "denies": True}); run({"denies": True})
    assert seen[0]["statement"] == {"to": "npc:1", "denies": True, "kind": "lying-about"}
    assert seen[1]["statement"] == {"to": "npc:1", "denies": True}
    assert all("statement" not in s for s in seen[2:])


def test_extraction_prompt_states_the_rule_with_no_samples():
    txt = al._SCENE_EXTRACT_INSTRUCTIONS
    assert "`denies`" in txt
    assert "e.g." not in txt[txt.index("`denies`") - 100: txt.index("`denies`") + 900]

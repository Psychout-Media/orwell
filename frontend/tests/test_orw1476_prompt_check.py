"""ORW-1476: the prompt check. A prompt that contradicts itself is found from one growing table of rules, repaired by a stated rule (the specific request
wins, the ban is narrowed), recorded through log_rings.record_soft_failure, and never blocks the game. Each fixed wording is pinned so its pair cannot return."""
import json
import os

import pytest

from src import orwell_prompt_check as C

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIX = json.load(open(os.path.join(ROOT, "tests", "fixtures", "orw1476_prompt_check_cases.json"), encoding="utf-8"))
CUSTOM = (C.EXAMPLE_PRONOUN_CODE, C.EXAMPLE_BANNED_CODE)


def _table_codes(text):
    return [h.code for h in C.check_text(text) if h.code not in CUSTOM]


def test_the_python_table_is_a_byte_identical_mirror_of_the_canonical_one():
    a = open(os.path.join(ROOT, "src", "domain", "promptCheckRules.json"), "rb").read()
    b = open(os.path.join(ROOT, "frontend", "src", "prompt_check_rules.json"), "rb").read()
    assert a == b


def test_the_shared_cases_hit_and_repair_exactly():
    assert len(FIX["cases"]) >= 16
    for c in FIX["cases"]:
        assert _table_codes(c["text"]) == c["hits"], c["name"]
        assert C.repair_text(c["text"]) == c["repaired"], c["name"]


def test_every_rule_in_the_table_has_a_hit_case_and_its_repair_clears_it():
    covered = {code for c in FIX["cases"] for code in c["hits"]}
    for rule in C.table()["rules"]:
        assert rule["code"] in covered, f"{rule['code']} has no hit case in the fixture"
        assert rule["winner"] and rule["why"] and rule.get("fix")
    for c in FIX["cases"]:
        if c["hits"]:
            assert _table_codes(c["repaired"]) == [], c["name"]


def test_a_ban_alone_or_an_ask_alone_is_not_a_contradiction():
    for name in ("gear with plain clothes", "no text vs plain place", "identity quota no share", "cap without match", "genesis role only"):
        case = next(c for c in FIX["cases"] if c["name"] == name)
        assert case["hits"] == [] and case["repaired"] == case["text"]


# ---------------------------------------------------------------- the two checks that need more than a pair of phrases
_EXAMPLE_SYSTEM = 'ONCAMERA: posture and gaze. Example: "leans toward the lens like he\'s about to cut in, a smirk at whatever he just said; shirt buttoned." Output JSON.'


def _pinned_call(gender):
    return [{"role": "system", "content": _EXAMPLE_SYSTEM},
            {"role": "user", "content": f"This houseguest's PINNED gender presentation is '{gender}' - every self-reference MUST use the matching pronouns."}]


@pytest.mark.parametrize("gender,want", [("woman", "she's"), ("nonbinary", "they're")])
def test_an_example_in_the_other_gender_is_repaired_to_the_pinned_one(gender, want):
    msgs = _pinned_call(gender)
    assert [h.code for h in C.check_messages(msgs)] == [C.EXAMPLE_PRONOUN_CODE]
    fixed = C.repair_messages(msgs)
    assert want in fixed[0]["content"] and C.check_messages(fixed) == []
    assert fixed[1] == msgs[1] and "he's" in msgs[0]["content"]  # the caller's messages are untouched


def test_an_example_in_the_pinned_gender_is_fine():
    assert C.check_messages(_pinned_call("man")) == []


def test_an_example_that_uses_a_banned_word_narrows_the_ban():
    t = 'Never use these words: then, mid-joke, someone. A line like "mid-joke grin, hands in pockets" is fine, for example "mid-joke grin".'
    t = 'Say it plainly. Never use these words: then, mid-joke, someone. Describe it, for example "a mid-joke grin, hands in pockets".'
    assert [h.code for h in C.check_text(t)] == [C.EXAMPLE_BANNED_CODE]
    fixed = C.repair_text(t)
    assert "Never use these words: then, someone." in fixed and "mid-joke" in fixed.split("Describe")[1] and C.check_text(fixed) == []


# ---------------------------------------------------------------- the guard: record, repair, never block
@pytest.fixture
def recorded(monkeypatch):
    from src import log_rings
    calls = []
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda cls, exc, **kw: calls.append((cls, str(exc), kw)))
    return calls


_WORK = next(c for c in FIX["cases"] if c["name"] == "gear vs work shirt")["text"]


def test_a_hit_is_repaired_and_recorded_never_sent_silently(recorded):
    msgs = [{"role": "system", "content": "x"}, {"role": "user", "content": _WORK}]
    out = C.guard_messages(msgs, "unit-site", user="u1")
    assert "safety gear" in out[1]["content"] and "work gear" not in out[1]["content"] and msgs[1]["content"] == _WORK
    assert len(recorded) == 1
    cls, text, kw = recorded[0]
    assert cls == "prompt-check:contradiction" and "photo-gear-ban-vs-work-clothes" in text
    assert kw["site"] == "unit-site" and kw["rule"] == "photo-gear-ban-vs-work-clothes" and "narrowed" in kw["corrected"]
    assert "navy" not in text and "faded gray" not in text  # a record names the rule, never the prompt's own words


def test_a_clean_prompt_is_returned_as_it_is_with_no_record(recorded):
    msgs = [{"role": "system", "content": "A plain prompt."}]
    assert C.guard_messages(msgs, "s") is msgs
    assert C.guard_text("A plain prompt.", "s") == "A plain prompt." and recorded == []


def test_guard_text_repairs_a_photo_prompt(recorded):
    out = C.guard_text(_WORK, "photo-prompt")
    assert C.check_text(out) == [] and len(recorded) == 1


def test_the_checker_failing_never_blocks_and_is_recorded(recorded, monkeypatch):
    monkeypatch.setattr(C, "check_messages", lambda m: (_ for _ in ()).throw(RuntimeError("boom")))
    monkeypatch.setattr(C, "check_text", lambda t: (_ for _ in ()).throw(RuntimeError("boom")))
    msgs = [{"role": "user", "content": _WORK}]
    assert C.guard_messages(msgs, "s") is msgs and C.guard_text(_WORK, "s") == _WORK
    assert [r[0] for r in recorded] == ["prompt-check:checker-failed"] * 2


def test_a_message_that_is_not_plain_text_is_passed_through(recorded):
    img = {"role": "user", "content": [{"type": "text", "text": _WORK}]}
    out = C.guard_messages([img, {"role": "user", "content": _WORK}], "s")
    assert out[0] is img and "safety gear" in out[1]["content"]


# ---------------------------------------------------------------- the call sites that are wired, and the wordings that are pinned
def test_genesis_messages_are_guarded_and_the_name_or_role_wording_is_gone(recorded, monkeypatch):
    from src import orwell_cast_genesis as G
    assert "use the name or the role" not in G._SYSTEM and "(use the role)" in G._SYSTEM and "NO first name for them" in G._SYSTEM
    brief = G.generate_season_brief(108108)
    assert C.check_messages(G.build_genesis_messages([{"id": "npc:1"}], brief)) == []
    assert recorded == []
    monkeypatch.setattr(G, "_SYSTEM", G._SYSTEM.replace("(use the role)", "(use the name or the role)", 1))
    msgs = G.build_genesis_messages([{"id": "npc:1"}], brief)
    assert "use the name or the role" not in msgs[0]["content"]
    assert [r[2]["rule"] for r in recorded] == ["genesis-identity-name-vs-no-first-name"] and recorded[0][2]["site"] == "cast-genesis"


def test_photo_brief_wording_pins_and_guards(recorded, monkeypatch):
    from src import orwell_photo_brief as P
    for text in (P.SYSTEM, P.EDITOR_SYSTEM):
        assert "Anything worn (jewellery" not in text
        assert "a lookSignature from the sheet is still written exactly, and then it counts as part of wear" in text
        assert "when the sheet has a lookSignature, write exactly that" in text
        assert C.check_text(text) == []
    assert P.build_messages([], {})[0]["content"] == P.SYSTEM and recorded == []
    monkeypatch.setattr(P, "SYSTEM", P.SYSTEM.replace("A signature you choose yourself that is worn", "Anything worn", 1)
                        .replace("; a lookSignature from the sheet is still written exactly, and then it counts as part of wear.", ".", 1))
    assert "Anything worn" in P.SYSTEM
    fixed = P.build_messages([], {})[0]["content"]
    assert "Anything worn" not in fixed and "still written exactly" in fixed
    assert [r[2]["rule"] for r in recorded] == ["brief-signature-exact-vs-worn-not-object"] and recorded[0][2]["site"] == "photo-brief"


def test_the_final_photo_prompt_is_guarded(recorded):
    from src import orwell_photo_brief as P
    out = P.final_prompt(_WORK, None, None, None)
    assert "work gear" not in out and "safety gear" in out
    assert [r[2]["site"] for r in recorded] == ["photo-prompt"]


def test_believability_messages_are_guarded(recorded, monkeypatch):
    from src import orwell_cast_believability as B
    monkeypatch.setattr(B, "JUDGE_RULE", "about 40% BIPOC. Do NOT make a monochrome or quota cast.")
    assert "quota" not in B.judge_messages([], {})[0]["content"]
    assert [r[2]["site"] for r in recorded] == ["cast-believability"]


# ---------------------------------------------------------------- the static prompts as built today
# A rule that still hits a live prompt is a contradiction whose wording sits in a file another lane holds. It is listed here WITH its owner and the one-line
# change (also on ORW-1476); an unlisted hit fails, so a new contradiction cannot slip in. A listed rule that no longer hits is fine: delete its line.
KNOWN_OPEN = {
    "oncamera-room-ask-vs-no-room": "orwell_cast_rules.py (open PRs 3809, 3812): the on-camera rule sentence",
    "identity-concept-naming-vs-no-name": "orwell_cast_authoring.py _SYSTEM (open PRs 3809, 3811, 3812, 3817): the identityConcept line",
    "identity-cap-vs-match-rates": "orwell_cast_identity.py _SYSTEM (ORW-1471 rewrites it)",
    "identity-no-quota-vs-share": "orwell_cast_identity.py _SYSTEM (ORW-1471)",
}


def _live_prompts():
    from src import orwell_cast_authoring as A, orwell_cast_genesis as G, orwell_cast_identity as I, orwell_photo_brief as P
    brief = G.generate_season_brief(108108)
    return {
        "card writer": A._SYSTEM, "photo sheet writer": A.PHOTO_SHEET_SYSTEM,
        "identity": I.build_identity_messages([{"id": "npc:1", "name": "A B"}])[0]["content"],
        "genesis": G.build_genesis_messages([{"id": "npc:1"}], brief)[0]["content"],
        "photo brief": P.SYSTEM, "photo brief editor": P.EDITOR_SYSTEM, "photo brief objects": P.OBJECTS_SYSTEM,
    }


def test_every_live_static_prompt_has_no_contradiction_that_is_not_listed_with_its_owner(recorded):
    found = {}
    for name, text in _live_prompts().items():
        for h in C.check_text(text):
            found.setdefault(h.code, []).append(name)
    assert set(found) <= set(KNOWN_OPEN), {k: v for k, v in found.items() if k not in KNOWN_OPEN}
    assert set(KNOWN_OPEN) <= {r["code"] for r in C.table()["rules"]}

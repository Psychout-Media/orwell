"""ORW-1244: a few of the narrator prompt's "never" lines are enforced in code, and nothing tested that enforcement (see docs/audits/2026-12-05-narrator-never-lines-test-coverage.md).
Each test below fails if its rule stops holding, with no model call. Roles only; sentences are invented."""
import importlib

AL = importlib.import_module("src.agent_loop")
TOOLS = importlib.import_module("src.tool_implementations")
OOC = importlib.import_module("src.ooc_aside")


# prompt: "NEVER say which tier it was or whether it was true" -> the truth marker never reaches the narrator
def test_the_confide_truth_marker_is_dropped_and_the_rest_kept():
    res = {"disclosed": True, "tier": "partial", "truthful": False, "content": "A small thing they kept to themselves."}
    out = TOOLS._strip_confide_truth(res)
    assert "truthful" not in out
    assert out["content"] == res["content"] and out["disclosed"] is True
    assert "truthful" in res, "the engine's own dict is not changed in place"


def test_a_confide_result_that_is_not_a_dict_passes_through():
    assert TOOLS._strip_confide_truth(None) is None
    assert TOOLS._strip_confide_truth("x") == "x"


# prompt: "never write the words engine, tool, advanceGame" / "never narrate your OWN process" / "no first-person operator asides"
def test_a_sentence_naming_a_tool_call_is_cut_and_the_scene_stays():
    out = AL._scrub_game_leak("The room goes quiet. I'll call advanceGame now. The housemate laughs.")
    assert "advanceGame" not in out
    assert "The room goes quiet." in out and "The housemate laughs." in out


def test_a_first_person_operator_aside_is_cut():
    out = AL._scrub_game_leak("The room goes quiet. Let me record this scene. The housemate laughs.")
    assert "record this" not in out
    assert "The housemate laughs." in out


def test_machinery_after_a_semicolon_is_cut_and_the_clause_before_it_stays():
    out = AL._scrub_game_leak("You can shade it or spin it; the engine will take it from there.")
    assert "engine" not in out and out.startswith("You can shade it or spin it")


def test_an_ordinary_houseguest_line_with_the_same_words_is_kept():
    text = "Let me check on the bread, a houseguest says. She laughs."
    assert AL._scrub_game_leak(text) == text


# prompt: the player's out-of-character aside "NEVER enters the fiction"
def test_an_out_of_character_span_is_removed_before_anything_is_recorded():
    assert OOC.strip_asides("I wave at the housemate. (( note to self: save this for later )) She waves back.") == "I wave at the housemate. She waves back."


def test_a_text_that_is_all_aside_leaves_nothing_to_record():
    assert OOC.strip_asides("ooc: what day is it") == ""

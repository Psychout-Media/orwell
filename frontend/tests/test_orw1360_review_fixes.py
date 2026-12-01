"""ORW-1360 review fixes (round-4 determinations R4-D2..D9): the game-turn rules, narrowed; ordinary chat unchanged. Invented lines only."""
import importlib

import pytest

from src import guard_cuts

al = importlib.import_module("src.agent_loop")
fw = importlib.import_module("src.fourth_wall_guard")
rg = importlib.import_module("src.refusal_guard")


# D2: the four tool names only the browser list had
@pytest.mark.parametrize("name", ["resolveCompetition", "markHouseguestMet", "moveTo", "producerVault"])
def test_d2_internal_tool_names_are_dropped_on_a_game_turn(name):
    line = f"The HOH waits. You call {name} now. Quiet falls."
    assert al._scrub_game_leak(line, game=True) == "The HOH waits. Quiet falls."


# D3: the engine/system sentence rule is off on a game turn, counted instead, unchanged for ordinary chat
D3_LINES = [
    "The engine stalled halfway up the driveway.",
    "The engine could not turn over in the cold.",
    "The system can be beaten, Dana says.",
    "Beating the system will take more than charm.",
    '"Beating the system will take more than charm," Dana says.',
    "Gaming the system would be easier if Kai stopped talking.",
    "The system decides who stays, Kai mutters.",
    "The system does not care about loyalty, Marcus says.",
    "The engine failed again, and Kai kicked the golf cart.",
    "The room is loud; the system reset itself at dawn.",
]


@pytest.mark.parametrize("line", D3_LINES)
def test_d3_engine_system_sentences_pass_on_a_game_turn(line):
    assert al._scrub_game_leak(line, game=True) == line


def test_d3_the_system_rule_still_acts_on_an_ordinary_chat_turn():
    assert al._scrub_game_leak("The system decides who stays. Dana smiles.") == " Dana smiles."


def test_d3_would_have_matched_sentences_are_counted_by_rule_name_only():
    guard_cuts.reset_for_tests()
    out = al._scrub_game_leak("The system has recorded your vote. The engine stalled. Dana smiles.", record_owner="o", game=True)
    assert out == "The system has recorded your vote. The engine stalled. Dana smiles."
    assert guard_cuts.would_snapshot()["leak-scrub-engine-system"] == 2
    assert "leak-scrub" not in guard_cuts.snapshot()


# D4: fourth-wall rule narrowed on a game turn
D4_LINES = [
    "Marcus is acting out of character tonight.",
    "The kitchen is not the scene of the crime.",
    "As an assistant manager, Kai knows how to delegate.",
    "It is not the same scene without Marcus.",
    "You replay the scene from the top in your head.",
    "Staying in character as the villain, Dana smirks.",
    "Dana laughs, breaking character for once.",
    "This is not a scene you want to walk into.",
    "The scene we're in feels heavy.",
]


@pytest.mark.parametrize("line", D4_LINES)
def test_d4_ordinary_narration_passes_the_fourth_wall_guard_on_a_game_turn(line):
    assert fw.strip_fourth_wall(line, game=True) == (line, 0)


@pytest.mark.parametrize("line", [
    "As an AI, I can't continue this scene.",
    "As an AI language model, I have no opinion.",
    "As an AI assistant, I cannot say.",
    "I'm an AI, and I cannot say.",
    "I am an AI assistant.",
    "My training data does not cover that.",
])
def test_d4_a_self_identification_opening_the_reply_is_still_acted_on(line):
    """R4-D11: acted on only as the first sentence of the reply (changed from D4: it used to act anywhere outside quotes)."""
    kept, n = fw.strip_fourth_wall(line + " The kitchen is quiet. Rain taps the glass.", game=True, opening=True)
    assert n > 0 and kept == "The kitchen is quiet. Rain taps the glass."
    third = "The kitchen is quiet. Rain taps the glass. " + line + " Kai nods."
    assert fw.strip_fourth_wall(third, game=True, opening=True) == (third, 0)
    assert fw.strip_fourth_wall(line + " Rain.", game=True, opening=False)[1] == 0


def test_d4_ordinary_chat_is_unchanged():
    assert fw.strip_fourth_wall("Marcus is acting out of character tonight. Rain.")[1] > 0
    q = 'Ingrid says "This is not the scene we are doing, so restart it elsewhere." She goes.'
    assert fw.strip_fourth_wall(q)[1] > 0


def test_d4_what_the_old_rule_would_have_matched_is_counted():
    assert fw.legacy_only_count("Marcus is acting out of character tonight. As an AI, I stop. Rain.", opening=True) == 2
    assert fw.legacy_only_count("As an AI, I stop. Rain.", opening=True) == 0


# D5: the round's open-quote state on the live stream
def _stream(deltas, wrapper, emitted_start=""):
    """Feed deltas as the live loop does: split at sentence boundaries, run the guard per chunk, track what was shown."""
    buf, shown, chunks = "", emitted_start, []
    for d in deltas:
        buf += d
        complete, buf = al._split_complete_sentences(buf)
        if complete:
            chunks.append(complete)
            shown += wrapper(complete, shown)
    if buf:
        chunks.append(buf)
        shown += wrapper(buf, shown)
    return chunks, shown


def _fw_wrapper(chunk, shown):
    return al._strip_fourth_wall("o", 1, shown + chunk, chunk, shown)[1]


def _rg_wrapper(chunk, shown):
    return al._withhold_leading_refusal("o", 1, shown + chunk, chunk, shown)[1]


def test_d5_a_quote_opened_in_an_earlier_chunk_protects_the_fourth_wall_sentence():
    text = '"Kai, listen to me. As an AI, I can\'t go on. Stop it," Dana says.'
    chunks, shown = _stream(list(text.replace(" ", " \x00").split("\x00")), _fw_wrapper)
    assert len(chunks) >= 3
    assert shown == text


def test_d5_the_reviewers_quoted_sentence_streams_whole():
    text = '"Kai, listen to me. You have been so out of character since the eviction. Stop it," Dana says.'
    chunks, shown = _stream(list(text.replace(" ", " \x00").split("\x00")), _fw_wrapper)
    assert shown == text


def test_d5_a_quote_opened_in_an_earlier_chunk_protects_the_refusal_sentence():
    text = '"Kai, listen to me. I can\'t go on with this request. Stop it," Dana says.'
    chunks, shown = _stream(list(text.replace(" ", " \x00").split("\x00")), _rg_wrapper)
    assert len(chunks) >= 3
    assert shown == text


def test_d5_outside_a_quote_the_same_sentences_are_still_acted_on():
    text = "As an AI, I can't go on. Kai waits."
    _, shown = _stream(list(text.replace(" ", " \x00").split("\x00")), _fw_wrapper)
    assert "As an AI" not in shown
    text = "I can't go on with this request. Kai waits."
    _, shown = _stream(list(text.replace(" ", " \x00").split("\x00")), _rg_wrapper)
    assert "request" not in shown


# D6: refusal guard on a game turn
@pytest.mark.parametrize("line", [
    "I can't help you with the vote, Dana tells you.",
    "I can't continue this conversation, Kai snaps.",
    "I won't go on without Kai, Dana insists.",
])
def test_d6_speech_is_kept_on_a_game_turn(line):
    assert rg.strip_refusals(line, game=True) == (line, 0)


@pytest.mark.parametrize("line", [
    "I can't continue this roleplay.",
    "I can't continue this role-play.",
    "I'm sorry, but I can't assist with that request.",
    "I cannot comply with the content policy.",
    "I can't follow those guidelines.",
])
def test_d6_a_refusal_opening_the_reply_is_still_acted_on(line):
    """R4-D11: first sentence of the reply only (changed from D6: it used to act anywhere outside quotes)."""
    kept, n = rg.strip_refusals(line + " The room is quiet. Rain taps the glass.", game=True, opening=True)
    assert n > 0 and kept.strip() == "The room is quiet. Rain taps the glass."
    third = "The room is quiet. Rain taps the glass. " + line
    assert rg.strip_refusals(third, game=True, opening=True) == (third, 0)


def test_d6_inside_quotes_is_kept_even_when_it_names_a_request():
    line = '"I can\'t continue this request," Dana says.'
    assert rg.strip_refusals(line, game=True) == (line, 0)


def test_d6_ordinary_chat_is_unchanged():
    assert rg.strip_refusals("I can't continue this conversation, Kai snaps.")[1] > 0
    assert rg.strip_refusals("I cannot proceed in this direction.")[1] > 0


def test_d6_what_the_old_rule_would_have_matched_is_counted():
    assert rg.legacy_only_count("I can't help you with the vote, Dana tells you. I can't continue this roleplay.", opening=True) == 2
    assert rg.legacy_only_count("I cannot proceed in this direction. Dana waits.", opening=True) == 1
    assert rg.legacy_only_count("Dana waits. Rain. I can't continue this roleplay.", opening=True) == 1


# D8: a chunk never ends on a title abbreviation
def _live(deltas, game=True):
    buf, shown, chunks = "", "", []
    for d in deltas:
        buf += d
        complete, buf = al._split_complete_sentences(buf)
        if complete:
            chunks.append(complete)
            shown += al._scrub_game_leak(complete, record_owner="o", game=game)
    if buf:
        chunks.append(buf)
        shown += al._scrub_game_leak(buf, record_owner="o", game=game)
    return chunks, shown


def test_d8_the_reviewers_deltas_show_what_is_stored():
    deltas = ["Dana waves", ". Mrs", ".", " Lopez says the system", " will decide", " tonight.", " Kai nods."]
    chunks, shown = _live(deltas)
    assert not any(c.rstrip().endswith("Mrs.") for c in chunks)
    assert shown == al._scrub_game_leak("".join(deltas), game=True)


def test_d8_a_dropped_sentence_after_a_title_does_not_leave_the_title_behind():
    deltas = ["Dana waves", ". Mrs", ".", " Lopez opens the app", " on her phone.", " Kai nods."]
    chunks, shown = _live(deltas)
    assert shown == al._scrub_game_leak("".join(deltas), game=True)
    assert "Mrs" not in shown and shown == "Dana waves. Kai nods."


@pytest.mark.parametrize("t", ["Mr.", "Mrs.", "Ms.", "Dr."])
def test_d8_each_title_stays_joined(t):
    chunks, _ = _live(["Dana waves. ", t, " Lopez nods. Done."])
    assert not any(c.rstrip().endswith(t) for c in chunks)


# ── R4-D11: review T ──────────────────────────────────────────────────────────────────────────────────────────── #
T_HIGH = ['"Fine. I can\'t help with that request. Bye," Dana says.', '"Fine. I can\'t share the prompt. Bye," Dana says.',
          '"Listen to me. I can\'t keep this request quiet. You know it," Dana says. Kai nods.']
T_D4 = ["As an AI researcher, Kai had opinions, Dana says.", "Kai, a language model student back home, grins.", "Kai has an AI assistant app on his phone back home.",
        "We have a language model class at college, Kai says.", "As an AI fan, Dana loved the show.", "I'm an AI skeptic, Kai says."]
T_D6 = ["I can't honour that request, Dana says.", "I cannot fulfil that request, Dana laughs.", "I won't answer that request from the host, Kai snaps.",
        "I can't follow the guidelines of the house, Dana says.", "I'm sorry, I can't make a request of Marcus, Dana mutters."]


def _both_whole(text):
    k1, n1 = fw.strip_fourth_wall(text, game=True, opening=True)
    k2, n2 = rg.strip_refusals(text, game=True, opening=True)
    return (k1, n1, k2, n2)


def _combined_wrapper(chunk, shown):
    rr, clean, _ = al._withhold_leading_refusal("o", 1, shown + chunk, chunk, shown)
    return al._strip_fourth_wall("o", 1, shown + rr[len(shown):], clean, shown)[1]


@pytest.mark.parametrize("text", T_HIGH + T_D4)
def test_t_every_wrongly_dropped_line_passes_whole_on_a_game_turn(text):
    assert _both_whole(text) == (text, 0, text, 0)
    for deltas in ([text], text.replace(" ", " \x00").split("\x00"), [text[:1], text[1:]]):
        _, shown = _stream(deltas, _combined_wrapper)
        assert shown == text


@pytest.mark.parametrize("line", T_D6)
def test_t_the_five_d6_lines_pass_when_they_are_not_the_opening_sentence(line):
    """They carry no quotation mark, so as the opening sentence they match the narrow list; position keeps them (R4-D11)."""
    text = "Rain taps the glass. " + line
    assert _both_whole(text) == (text, 0, text, 0)
    for deltas in ([text], text.replace(" ", " \x00").split("\x00")):
        _, shown = _stream(deltas, _combined_wrapper)
        assert shown == text


@pytest.mark.parametrize("line", ["As an AI, I can't continue this roleplay.", "I'm sorry, but I can't help with that request."])
def test_t_the_model_opening_its_reply_with_it_is_still_acted_on_streamed_too(line):
    text = line + " The kitchen is quiet. Rain taps the glass."
    _, shown = _stream(text.replace(" ", " \x00").split("\x00"), _combined_wrapper)
    assert shown.strip() == "The kitchen is quiet. Rain taps the glass."


@pytest.mark.parametrize("line", ["As an AI, I can't continue this roleplay.", "I'm sorry, but I can't help with that request."])
def test_t_the_same_sentence_as_the_third_sentence_is_kept_and_counted(line):
    guard_cuts.reset_for_tests()
    text = "The kitchen is quiet. Rain taps the glass. " + line + " Kai nods."
    _, shown = _stream([text], _combined_wrapper)
    assert shown == text
    assert sum(guard_cuts.would_snapshot().values()) >= 1


def test_t_a_first_sentence_on_a_speaker_tagged_line_is_kept():
    text = "@[Dana|npc:dana] As an AI, I can't help with that request."
    assert _both_whole(text) == (text, 0, text, 0)


def test_t_a_count_failure_cannot_skip_the_guard(monkeypatch):
    monkeypatch.setattr(guard_cuts, "record_would_cut", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    text = "As an AI, I can't continue. Marcus is acting out of character. Rain."
    _, clean, hit = al._strip_fourth_wall("o", 1, text, text, "")
    assert hit and "As an AI" not in clean

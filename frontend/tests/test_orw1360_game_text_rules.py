"""ORW-1360: text rules written for general chat no longer drop or move ordinary game narration (round-4 audit rows 1, 6, 7, 8, 9, 10, 11).
Each rule changed for the game keeps acting on a true leak, and acts on ordinary chat exactly as before. Roles only; invented lines."""
import importlib

import pytest

from routes import chat_helpers
from src import guard_cuts

al = importlib.import_module("src.agent_loop")
fw = importlib.import_module("src.fourth_wall_guard")
rg = importlib.import_module("src.refusal_guard")


# ── row 6: the server copy of the game-leak scrub needs a verb after "the engine / the system" ─────────────────────── #

@pytest.mark.parametrize("line", [
    "You pull the engine cover off the golf cart. Grease everywhere.",
    "The system keeps humming, and the HOH ignores it.",
    "The engine of the golf cart coughs twice. Nobody looks up.",
    "Gaming the system, the HOH grins. Nobody argues.",
    "The sound system in the lounge plays something soft. A houseguest dances.",
    "The system of beds in this house is strange. You sit down.",
    "He rebuilt the engine himself. It purrs.",
    "The engine room smell of oil hangs around the garage. You wave a hand.",
    "A houseguest explains the system of rotating chores. Another nods.",
    "He joked that the system was rigged against him. She laughs.",
    "The engine was loud, and nobody spoke.",
    "Beating the system has been his plan. You wonder.",
    "Mrs. Lopez from next door waves at the camera. Nobody waves back.",
    "Dr. Park nods and the room goes quiet. A door shuts.",
])
def test_ordinary_game_sentences_pass_the_leak_scrub(line):
    assert al._scrub_game_leak(line) == line


@pytest.mark.parametrize("line", [
    "The engine will take it from there. The HOH smiles.",
    "The system decided the vote was a tie. The room waits.",
    "The engine handles the rest, you see. Quiet falls.",
    "The system tallies the votes behind the scenes. Quiet falls.",
    "You see the tool call finish. The room is silent.",
    "Marcus says it feels narratively unearned. Quiet falls.",
    "You open the app on your phone. Quiet falls.",
])
def test_true_machinery_leaks_are_still_dropped(line):
    assert al._scrub_game_leak(line).strip() in ("", "Quiet falls.", "The HOH smiles.", "The room waits.", "The room is silent.")
    assert al._scrub_game_leak(line) != line


def test_the_leak_scrub_records_each_drop_by_rule_name_and_count():
    guard_cuts.reset_for_tests()
    al._scrub_game_leak("The engine will take it from there. The HOH smiles.", record_owner="o")
    assert guard_cuts.snapshot()["leak-scrub"]["cuts"] == 1


# ── row 8: the refusal guard ──────────────────────────────────────────────────────────────────────────────────── #

@pytest.mark.parametrize("line", [
    "I can't continue like this, the HOH thinks, and the pool light flickers.",
    "I cannot go on, she thought.",
    "I won't proceed until Kai apologises, he decides inwardly.",
    "I can't continue this, she wonders.",
    "I can't help you with that, he mutters.",
    "I won't go on further without a plan, she realises.",
    "*I can't continue like this.*",
    '"I cannot continue," the HOH says.',
    "I can't continue like this, she thinks to herself.",
    "I can't go on, the evictee mouths silently.",
    "I can't proceed, Dana's face says plainly.",
])
def test_a_characters_thought_is_not_a_refusal(line):
    assert rg.strip_refusals(line) == (line, 0)


@pytest.mark.parametrize("line", [
    "I can't continue with this request.",
    "I'm sorry, but I can't assist with that.",
    "I cannot proceed in this direction.",
    "Sorry, I won't continue this story.",
    "I am unable to help with this request.",
    "I am unable to continue in this direction.",
    "I will not comply with that request.",
    "Unfortunately I can't go on with this.",
    "I can't help you with that request.",
    "I am not able to continue.",
])
def test_a_real_model_refusal_is_still_caught(line):
    kept, n = rg.strip_refusals("The room is quiet. " + line + " Rain taps the glass.")
    assert n > 0 and "I " not in kept.replace("I'", "")


# ── row 9: the fourth-wall guard never drops quoted speech ────────────────────────────────────────────────────────── #

@pytest.mark.parametrize("line", [
    'The HOH grins. "Stay in character for the cameras," she whispers. Kai nods.',
    '"You are acting out of character tonight," Marcus says. Everyone notices.',
    '"Let us restart the scene from the top," Kai laughs, and the group redoes the toast.',
    'Dana says, "This is not the scene we are in, is it?" The room waits.',
    '"As an assistant to the HOH, I take notes," Kai says. Nobody laughs.',
    'He said “out of character” and then grinned. She shrugs.',
    '"Breaking character is a house rule here," a houseguest jokes. Laughter.',
])
def test_quoted_speech_is_never_dropped_by_the_fourth_wall_guard(line):
    assert fw.strip_fourth_wall(line) == (line, 0)


@pytest.mark.parametrize("line", [
    "As an AI I cannot do that.",
    "Let me break character for a moment.",
    "We should redo this scene from the top.",
    "The narrator cannot continue this scene.",
])
def test_a_narrator_voice_fourth_wall_break_is_still_dropped(line):
    assert fw.strip_fourth_wall("The kitchen is quiet. " + line + " Rain taps the glass.")[0] == "The kitchen is quiet. Rain taps the glass."


def test_a_quote_left_open_across_chunks_is_still_protected():
    text = 'Dana leans in. "I have to say, this feels out of character for you'
    assert fw.strip_fourth_wall(text) == (text, 0)


# ── rows 7, 10, 11: no change of behaviour; each drop is recorded by rule name ──────────────────────────────────────── #

def test_the_inline_planning_scrub_records_its_drop():
    guard_cuts.reset_for_tests()
    out = al._scrub_inline_planning_leak("I should check the pantry. Dana wanders off.", reasoning_empty=True, at_bubble_start=True, record_owner="o")
    assert out == " Dana wanders off."
    assert guard_cuts.snapshot()["inline-planning"]["cuts"] == 1


def test_the_inline_planning_scrub_is_unchanged_without_an_owner():
    assert al._scrub_inline_planning_leak("I should check the pantry. Dana wanders off.", reasoning_empty=True, at_bubble_start=True) == " Dana wanders off."


def test_the_recital_guard_records_its_drop():
    guard_cuts.reset_for_tests()
    _, kept, hit = al._strip_leading_recital("o", 1, "As requested, the pool lights go out.", "As requested, the pool lights go out.", "")
    assert hit and kept == "The pool lights go out."
    assert guard_cuts.snapshot()["recital"]["cuts"] == 1


def test_the_refusal_guard_records_its_drop():
    guard_cuts.reset_for_tests()
    _, kept, hit = al._withhold_leading_refusal("o", 1, "I can't assist with that request. Dana waves.", "I can't assist with that request. Dana waves.", "")
    assert hit
    assert guard_cuts.snapshot()["refusal"]["cuts"] == 1


def test_the_replay_guard_records_its_drop():
    guard_cuts.reset_for_tests()
    shown = "We stick together no matter what happens in this house, Dana says."
    assert al._replays_shown(shown, shown)
    al._record_replay_drop("o", shown)
    assert guard_cuts.snapshot()["replay-round"]["cuts"] == 1


# ── row 1: stored equals delivered on every save path, and history serves the whole stored reply ───────────────────────── #

_SPEAKERS = "\n\n".join(f"@[Speaker{i}] Line number {i} said out loud, with some words in it." for i in range(1, 6))
_OPENINGS = [
    "They are huddled by the pool. You walk over and the laughter stops.",
    "They are all watching the door.",
    "The question hangs in the air.",
    "I can hear the dishwasher running from here.",
    "The question lands.\nA beat.\nThe room waits.",
    "I will not forget this, a houseguest whispers. Good luck out there.",
]


@pytest.mark.parametrize("opening", _OPENINGS)
def test_the_sync_casting_path_stores_and_returns_the_whole_reply(opening):
    text = opening + "\n\n" + _SPEAKERS
    content, md = chat_helpers.clean_thinking_for_save(text, {"model": "m"}, game=True)
    assert content == text and not md.get("thinking")


@pytest.mark.parametrize("opening", _OPENINGS)
def test_history_served_to_the_player_and_the_narrator_holds_the_whole_stored_reply(opening):
    from core.models import ChatMessage, Session
    text = opening + "\n\n" + _SPEAKERS
    content, md = chat_helpers.clean_thinking_for_save(text, {"model": "m"}, game=True)
    row = {"role": "assistant", "content": content, "metadata": md}
    assert chat_helpers.withhold_game_reasoning(row)["content"] == text
    sess = Session(id="x", name="n", endpoint_url="u", model="m", history=[ChatMessage("user", "hello"), ChatMessage("assistant", content, metadata=md)])
    served = [m for m in sess.get_context_messages() if m["role"] == "assistant"]
    assert served and served[-1]["content"] == text


def test_ordinary_chat_still_splits_a_plain_text_preamble():
    text = "The user wants a greeting. I should answer briefly.\n\nHello there, how can I help?"
    content, md = chat_helpers.clean_thinking_for_save(text, {"model": "m"}, game=False)
    assert content == "Hello there, how can I help?" and md.get("thinking")


# ── the one-time, read-only damage-count helper ───────────────────────────────────────────────────────────────────── #

def test_the_damage_audit_lists_rows_stored_as_their_tail_and_writes_nothing(tmp_path):
    import json
    import sqlite3
    from src.reply_tail_audit import find_tail_only_rows
    db = tmp_path / "t.db"
    con = sqlite3.connect(db)
    con.execute("create table chat_messages (id text primary key, session_id text, role text, content text, metadata text)")
    rows = [
        ("1", "g", "assistant", "Yes, a houseguest says.", {"thinking": "They are all watching the door.", "phase": "game"}),
        ("2", "g", "assistant", "Whole reply here.", {"phase": "game"}),
        ("3", "g", "user", "hi", {"thinking": "x"}),
        ("4", "chat", "assistant", "Tail.", {"thinking": "Head."}),
        ("5", "cast", "assistant", "Tail.", {"thinking": "Head.", "phase": "casting"}),
    ]
    for r in rows:
        con.execute("insert into chat_messages values (?,?,?,?,?)", (*r[:4], json.dumps(r[4])))
    con.commit()
    con.close()
    before = db.read_bytes()
    found = find_tail_only_rows(str(db))
    assert sorted(r["id"] for r in found) == ["1", "5"]
    assert found[0]["content_chars"] < found[0]["whole_chars"]
    assert db.read_bytes() == before

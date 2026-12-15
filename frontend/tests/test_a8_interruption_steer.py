"""A8: the NPC-interruption steer. The engine decides who/why (board.interruption); the FE only voices it. Roles only."""
import importlib

importlib.import_module("src.agent_tools")
ch = importlib.import_module("routes.chat_helpers")


def test_each_desire_has_a_voiced_entrance():
    for d in ("campaign", "plea", "probe", "check-in", "gossip"):
        s = ch._interruption_steer({"interruption": {"npc": "the Role", "desire": d}})
        assert "engine-decided" in s and "the Role steps into" in s and "invent no outcome" in s


def test_absent_or_malformed_interruption_is_silent():
    assert ch._interruption_steer({}) == ""
    assert ch._interruption_steer({"interruption": None}) == ""
    assert ch._interruption_steer({"interruption": {"desire": "plea"}}) == ""
    assert ch._interruption_steer(None) == ""


def test_unknown_desire_falls_back_to_check_in():
    assert "word with the player" in ch._interruption_steer({"interruption": {"npc": "X", "desire": "???"}})


def test_orw261_a_chosen_tell_is_voiced_not_invented():
    s = ch._interruption_steer({"interruption": {"npc": "the Role", "desire": "check-in", "tells": "They tell you, in confidence and in their own words, that they are X."}})
    assert "choose to confide" in s and "that they are X." in s and "Add no outcome" in s
    assert "choose to confide" not in ch._interruption_steer({"interruption": {"npc": "the Role", "desire": "check-in"}})


def test_orw1535_a_break_in_on_a_private_word_is_voiced_and_never_speaks_for_the_player():
    s = ch._interruption_steer({"interruption": {"npc": "the Nominee", "desire": "plea", "breaksInOn": "the Partner"}})
    assert "breaks in on the player's private word with the Partner" in s and "engine-decided" in s
    assert "Do not speak or decide for the player" in s and "invent no outcome" in s
    assert "breaks in" not in ch._interruption_steer({"interruption": {"npc": "the Nominee", "desire": "plea"}})


def test_orw1603_the_take_away_ask_and_the_engines_answer_are_voiced_and_never_speak_for_the_player():
    base = {"by": "the Nominee", "partner": "the Partner"}
    asked = ch._take_away_steer({"takeAway": {**base, "state": "asked"}})
    assert "has NOT answered yet" in asked and "do not have the Partner agree, refuse or leave" in asked and "Do not speak or decide for the player" in asked
    went = ch._take_away_steer({"takeAway": {**base, "state": "went"}})
    assert "the Partner goes with the Nominee" in went and "private talk is over" in went and "Do not speak or decide for the player" in went
    stayed = ch._take_away_steer({"takeAway": {**base, "state": "stayed"}})
    assert "stays with the player" in stayed and "that counted" in stayed
    assert ch._take_away_steer({}) == "" and ch._take_away_steer({"takeAway": {"state": "went"}}) == ""

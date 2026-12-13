"""ORW-1535: a houseguest who breaks in on a private word is SHOWN: the steer says so plainly, hands the narrator no outcome, and an ordinary interruption reads as before."""
from routes import chat_helpers as H


def test_a_break_in_on_a_private_word_is_voiced_plainly_with_no_outcome():
    s = H._interruption_steer({"interruption": {"npc": "Role A", "desire": "plea", "breaksIn": True}})
    assert "breaks in on the private word" in s and "could not wait" in s
    assert "Show it plainly" in s and "Invent no outcome" in s


def test_an_ordinary_interruption_is_unchanged():
    s = H._interruption_steer({"interruption": {"npc": "Role A", "desire": "plea"}})
    assert "steps into the player's conversation" in s and "private word" not in s


def test_a_break_in_that_also_confides_keeps_the_engine_authored_sentence():
    """cubic/greptile on #4313: the breaksIn branch returned before the `tells` branch, so a disclosure the engine had already recorded as told was never voiced."""
    s = H._interruption_steer({"interruption": {"npc": "Role A", "desire": "plea", "breaksIn": True, "tells": "Role A says they are seeing someone back home."}})
    assert "breaks in on the private word" in s
    assert "Role A says they are seeing someone back home." in s

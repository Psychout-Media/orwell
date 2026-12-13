"""ORW-1603: a houseguest taking the player's talk partner away is SHOWN: the ask (the partner has not answered; the player may object through askForPrivacy), and the answer (who left with whom, or the refusal). Names only."""
from routes import chat_helpers as H


def test_the_ask_is_shown_and_the_narrator_decides_nothing():
    s = H._talk_pull_steer({"talkPull": {"puller": "Role A", "partner": "Role B"}})
    assert "asks to borrow Role B" in s and "has NOT answered yet" in s
    assert "call askForPrivacy with npcIds naming Role A (their id, or the name Role A)" in s and "Invent no reason" in s


def test_went_says_who_left_with_whom():
    s = H._talk_pull_steer({"talkPull": {"puller": "Role A", "partner": "Role B", "outcome": "went"}})
    assert "Role B went with Role A" in s and "left the room together" in s and "Write neither of them back" in s


def test_stayed_shows_the_refusal():
    s = H._talk_pull_steer({"talkPull": {"puller": "Role A", "partner": "Role B", "outcome": "stayed"}})
    assert "told Role A no and stayed" in s


def test_no_pull_no_steer():
    assert H._talk_pull_steer({}) == "" and H._talk_pull_steer({"talkPull": {"puller": "Role A"}}) == ""

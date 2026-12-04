"""ORW-1449 (dev practice season, turn 132): the reply read the vote ("nine for one, four for the other") and a houseguest said the evictee's name to someone, but nobody announced who was
evicted, and the check passed it because the name appeared. The eviction RESULT is voiced only when a sentence names the evictee and says they were evicted. Roles only."""
import importlib

importlib.import_module("src.agent_tools")
ch = importlib.import_module("routes.chat_helpers")

NOTE = {"label": "the eviction result", "names": ["Role Bravo"], "counts": [9, 4]}
WRONG = ('The last of the ballots comes out of the Diary Room, and the house is still.\n\nRole Bravo "Role Alpha, I\'m sorry." Role Charlie says it from where she\'s standing.\n\n'
         "The votes are read, and the room hears them all - nine for one, four for the other - and a sound goes through the house.")


def test_a_name_in_dialogue_and_a_count_is_not_the_announcement():
    assert ch._ceremony_beat_unvoiced(WRONG, NOTE) is True


def test_the_result_named_and_called_an_eviction_is_voiced():
    ok = WRONG + "\n\nThe host turns to the camera. By a vote of nine to four, Role Bravo has been evicted from the Big Brother house."
    assert ch._ceremony_beat_unvoiced(ok, NOTE) is False


def test_the_exit_in_the_next_sentence_counts():
    ok = "The room goes quiet. Role Bravo stands. She has been voted out, and she walks to the door."
    assert ch._ceremony_beat_unvoiced(ok, NOTE) is False


def test_other_ceremony_beats_keep_the_plain_name_check():
    nom = {"label": "nominations", "names": ["Role Bravo"]}
    assert ch._ceremony_beat_unvoiced("Role Bravo is nominated.", nom) is False
    assert ch._ceremony_beat_unvoiced("Nobody is named.", nom) is True


def test_the_reground_fires_for_the_wrong_reply():
    ch.note_ceremony_beat_for_voicing("u1449", "the eviction result", ["Role Bravo"])
    k = ch._desync_key("u1449")
    ch._CEREMONY_UNVOICED[k]["counts"] = [9, 4]
    import asyncio
    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(ch.record_post_turn_desync_check("u1449", WRONG))
    finally:
        loop.close(); asyncio.set_event_loop(asyncio.new_event_loop())
    segs = ch._reground_segments(k)
    assert any("RE-GROUND ON THE CEREMONY" in str(x) for x in segs)
    ch._DESYNC_REGROUND.pop("u1449", None); ch._CEREMONY_UNVOICED.pop(k, None)

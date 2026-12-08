"""ORW-1126 (prod casting, 11-28): with a cast photo already on file the casting host asked for one, introduced herself twice in a row and said the photo was handled and still open in one reply.
The photo is recorded before casting speaks (#3478, test_orw1126_carried_photo_recorded.py); this pins the other two: the casting note that rides every pre-game turn now says to introduce once and to speak of the photo one way."""
from routes import chat_helpers as ch


def test_the_casting_note_tells_the_host_to_introduce_once():
    note = ch.CASTING_NO_REASK_NOTE
    assert "Introduce yourself ONCE" in note and "never introduce yourself or your role again" in note


def test_the_casting_note_never_calls_a_handled_photo_open():
    assert "do not call the slot open" in ch.CASTING_NO_REASK_NOTE


def test_the_note_still_forbids_re_asking_and_still_finalizes():
    note = ch.CASTING_NO_REASK_NOTE
    assert "do NOT re-ask" in note and "FINALIZE" in note and "createCharacter" in note

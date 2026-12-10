"""ORW-1313 (TC-5.3 acceptance 4): a houseguest's invitation to a place carries the room to the engine."""
from src import orwell_open_ledger as ol
from src.orwell_engine import open_ledger_args

ALLOWED = {"npc:1", "npc:2"}


def _entry(**kw):
    base = {"text": "I'll be up in the HOH room, come find me.", "speaker": "npc:1", "addressedTo": ["player"], "kind": "plan"}
    base.update(kw)
    return base


def test_a_room_id_survives_for_a_houseguest_speaking_to_the_player():
    out = ol.clean_entries({"entries": [_entry(place="hoh-room")]}, ALLOWED)
    assert out and out[0]["place"] == "hoh-room"
    assert open_ledger_args(out[0])["place"] == "hoh-room"


def test_a_made_up_room_or_the_diary_room_is_dropped_but_the_entry_stays():
    for bad in ("the moon", "diary-room", "HOH room", 7):
        out = ol.clean_entries({"entries": [_entry(place=bad)]}, ALLOWED)
        assert out and "place" not in out[0]
        assert "place" not in open_ledger_args(out[0])


def test_the_players_own_words_or_an_invitation_to_someone_else_carry_no_place():
    assert "place" not in ol.clean_entries({"entries": [_entry(speaker="player", addressedTo=["npc:1"], place="kitchen")]}, ALLOWED)[0]
    assert "place" not in ol.clean_entries({"entries": [_entry(addressedTo=["npc:2"], place="kitchen")]}, ALLOWED)[0]


def test_the_extraction_prompt_lists_the_room_ids():
    p = ol._system_prompt()
    assert '"place"' in p and "hoh-room" in p and "diary-room" not in p


def test_orw1313_change_of_plan_directive_hands_reason_without_script():
    import importlib
    ch = importlib.import_module("routes.chat_helpers")
    d = ch._invitation_broke_directive([{"who": {"id": "npc:1", "name": "Role A"}, "why": "pulled-away"}, {"who": {"id": "npc:2", "name": "Role B"}, "why": "lapsed"}])
    assert "Role A was pulled away" in d and "Role B waited" in d and "own manner" in d
    for bad in (None, {}, [], [{"who": {"name": "Role A"}, "why": "x"}], [{"why": "lapsed"}]):
        assert ch._invitation_broke_directive(bad) is None
    assert "invitationBroke" in open(ch.__file__, encoding="utf-8").read()

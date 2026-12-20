"""C6b (ORW-249, ORW-1558): absent houseguests and invented ones written into untagged narration. Roles only: fake names, no reply text in any detail."""
import importlib.util, pathlib
spec = importlib.util.spec_from_file_location("live_short", pathlib.Path(__file__).parent / "live_short.py")
ls = importlib.util.module_from_spec(spec); spec.loader.exec_module(ls)

CAST = ["Alpha Role", "Bravo Role", "Charlie Role", "Delta Role", "Me Player"]


def turn(text, room=("Alpha Role", "Bravo Role"), label="t1"):
    return {"label": label, "phase": "veto-competition", "text": text, "room_start": list(room), "room_end": list(room), "rooms_known": True, "cast": CAST, "player": "Me Player"}


def bad(turns):
    return [r for r in ls.absent_prose_findings(turns) if not r[1]]


def test_a_present_houseguest_acting_is_green():
    assert not bad([turn("Alpha Role leans on the counter and laughs. Bravo smiles.")])


def test_an_absent_houseguest_acting_in_prose_is_found_by_full_name_and_first_name():
    for text in ("Charlie Role walks in and sits beside you.", "Charlie sits beside you and smiles.", "“Sure,” Delta says, and nods."):
        r = bad([turn(text)])
        assert [x[0] for x in r] == ["C6b-absent-people-in-prose[t1]"] and r[0][3] == "fail", text


def test_a_tagged_speaker_line_is_left_to_c6():
    assert not bad([turn("GCCharlie Role — Hello there.\nThe room hums.")])


def test_a_sentence_that_places_them_elsewhere_or_reports_them_is_not_a_presence_claim():
    assert not bad([turn("Alpha Role says Charlie Role walked upstairs. You heard that Delta Role laughed about it. Charlie Role would sit with you if she could.")])


def test_an_invented_full_name_acting_is_found_and_a_cast_name_or_stage_word_is_not():  # ORW-1558
    r = bad([turn("Zeta Nobody steps through the door and nods at you.")])
    assert [x[0] for x in r] == ["C6b-invented-houseguest[t1]"]
    assert not bad([turn("Big Brother says nothing. Alpha Role nods. Me Player stands still. Living Room turns quiet.")])


def test_details_carry_no_name_or_text_and_the_coverage_note_counts_turns():
    r = ls.absent_prose_findings([turn("Charlie Role walks in and sits beside you."), turn("Zeta Nobody steps in.", label="t2")])
    for _, _, detail, _ in r:
        assert "Role" not in detail and "Nobody" not in detail and "walks" not in detail
    assert r[-1][0] == "C6b-turns-read" and r[-1][3] == "note" and r[-1][1] and "2 played turn(s)" in r[-1][2] and "not a full proof" in r[-1][2]


def test_a_turn_with_no_room_data_or_no_cast_is_not_read():
    t = turn("Charlie Role walks in."); t["rooms_known"] = False
    u = turn("Charlie Role walks in."); u["cast"] = []
    assert not bad([t, u]) and "0 played turn(s)" in ls.absent_prose_findings([t, u])[-1][2]


def test_a_possessive_is_not_the_name_acting():
    assert not bad([turn("Alpha Role's hands fold in her lap. Bravo Role’s hands tremble.")])   # a real cast member's possessive is not an invented houseguest
    assert not bad([turn("Delta Role's hands fold in her lap.")])   # absent but only possessed, not acting
    assert [x[0] for x in bad([turn("Zeta Nobody walks over. Zeta Nobody's hands shake.")])] == ["C6b-invented-houseguest[t1]"]   # a non-cast full name acting is still invented


def test_a_sentence_opener_plus_a_cast_first_name_is_not_an_invented_name():
    assert not bad([turn("Then Alpha steps down from the stairs. Now Bravo nods. Finally Delta walks in.", room=("Alpha Role", "Bravo Role", "Delta Role"))])
    assert not bad([turn("Then Zeta steps down from the stairs.")])   # an opener plus a word that is no cast name is not a full name either


def test_a_two_word_name_sharing_nothing_with_the_cast_and_acting_is_still_invented():
    assert [x[0] for x in bad([turn("Yankee Nobody steps down from the stairs.")])] == ["C6b-invented-houseguest[t1]"]
    assert not bad([turn("Alpha Nobody steps down.")])   # shares a first name with the cast: not called invented

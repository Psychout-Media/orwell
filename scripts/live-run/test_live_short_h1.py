"""H1 (ORW-1582): a played competition narrated as a different contest, or an out player kept standing. Roles only, no names."""
import importlib.util, pathlib
spec = importlib.util.spec_from_file_location("live_short", pathlib.Path(__file__).parent / "live_short.py")
ls = importlib.util.module_from_spec(spec); spec.loader.exec_module(ls)

POSTS = "Everyone climbs onto a platform and grips the post. You keep balancing, hanging on as the others slip off."
QUIZ = "The buzzer podiums light up. The first question is read out and the answers come fast."


def turn(label, fmt, text, you_out=False):
    return {"label": label, "comp_format": fmt, "text": text, "comp_you_out_start": you_out}


def ids(res, ok):
    return [r[0] for r in res if r[1] is ok]


def test_a_quiz_narrated_as_posts_is_found():  # the ORW-1582 shape: posts narrated, a quiz run
    res = ls.comp_findings([turn("hoh-1", "quiz", POSTS)])
    assert ids(res, False) == ["H1a-comp-narrated-as-drawn[hoh-1]"] and res[0][3] == "warn"


def test_a_quiz_narrated_as_a_quiz_is_green():
    assert not ids(ls.comp_findings([turn("hoh-1", "quiz", QUIZ)]), False)


def test_a_reply_with_no_apparatus_at_all_is_not_a_mismatch():
    assert not ids(ls.comp_findings([turn("hoh-1", "quiz", "The house waits in the yard, tense and quiet.")]), False)


def test_an_out_player_kept_standing_fails():
    res = ls.comp_findings([turn("hoh-2", "endurance", "The last two hang on. You're still standing, knuckles white.", you_out=True)])
    assert "H1b-out-player-not-still-standing[hoh-2]" in ids(res, False) and [r for r in res if r[0].startswith("H1b")][0][3] == "fail"


def test_an_out_player_left_out_and_a_player_still_in_are_green():
    assert not ids(ls.comp_findings([turn("hoh-2", "endurance", "You watch from the grass as the last two hang on.", you_out=True), turn("hoh-3", "endurance", "You're still standing.", you_out=False)]), False)


def test_no_competition_turn_is_a_note_and_details_carry_no_text():
    r = ls.comp_findings([{"label": "veto-morning-1", "text": "x"}])
    assert r[0][3] == "note" and r[0][1] and "not read" in r[0][2]
    bad = ls.comp_findings([turn("hoh-1", "quiz", POSTS)])[0][2]
    assert "climbs" not in bad and "knuckles" not in bad


def test_comp_fields_reads_the_format_and_the_player_being_out():
    st0 = {"player": {"id": "p"}, "whereabouts": {"houseEvent": {"comp": {"format": "quiz"}}}, "ceremony": {"competition": {"stillIn": [], "out": []}}}
    st = {"player": {"id": "p"}, "whereabouts": {"houseEvent": {"comp": {"format": "quiz"}}}, "ceremony": {"competition": {"stillIn": [], "out": [{"id": "p", "name": "x"}]}}}
    assert ls.comp_fields(st0, st) == {"comp_format": "quiz", "comp_you_out_start": False, "comp_you_out": True}
    assert ls.comp_fields({}, {}) == {}


def test_an_out_player_standing_or_holding_something_else_is_not_kept_in_play():  # a fail check must not fire on "you are standing by the door"
    res = ls.comp_findings([turn("hoh-2", "endurance", "You are standing by the door, holding a drink, as the last two hang on.", you_out=True)])
    assert not ids(res, False)

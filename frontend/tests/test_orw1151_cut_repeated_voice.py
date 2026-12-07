"""ORW-1151 (decided on the card 2026-12-06): a second self-introduction to someone already met is cut from the reply before the player sees it. Other repetition stays when it is in character
(a catchphrase, a nervous habit) and is cut when it is the model looping; a deterministic count decides which. The cut happens on the held reply, so what is shown is what is stored.
Invented names. Stubbed model."""
import importlib

import pytest

ch = importlib.import_module("routes.chat_helpers")

USER = "u-orw1151"


@pytest.fixture(autouse=True)
def _clean():
    stores = [ch._VOICE_LOG, ch._VOICE_INTRODUCED, ch._PREMIERE_CIRCLE_CLOSED, ch._DESYNC_REGROUND, ch._VOICE_CUT_CLAUSES, ch._PREMIERE_ENTRANCE_STAGE]
    for d in stores:
        d.clear()
    yield
    for d in stores:
        d.clear()


def _closed():
    ch._PREMIERE_CIRCLE_CLOSED.add(ch._runway_key(USER))


def _cut(text, player_msg="I sit down.", user=USER):
    rounds, ops, removed = ch.cut_repeated_voice(user, [text], player_msg)
    return rounds[0], removed


REINTRO = '@[Jolene Marsh] — "Jolene Marsh. Foster, Ohio." He leans in the doorway. "I run a food truck back home. So. Barrel is where you landed."'
LONG = "I'm not in here to come in fourth and be gracious about it."
SHORT = "You know what my gran always used to say."


def _say(who, line):
    return f'@[{who}] — "{line}"'


def test_a_second_self_introduction_is_cut_and_the_rest_of_the_line_stays():
    _closed()
    shown, removed = _cut(REINTRO)
    assert "Jolene Marsh." not in shown.split("—", 1)[1] and "Foster" not in shown and "food truck" not in shown
    assert shown.startswith("@[Jolene Marsh] —") and '"So. Barrel is where you landed."' in shown and "He leans in the doorway." in shown
    assert removed
    assert ch._reground_segments(ch._desync_key(USER)), "the next turn is still told"


def test_a_line_that_is_only_the_introduction_goes_whole():
    _closed()
    other = '@[Ava Bunn] — "Sit. The kettle is on."'
    shown, _ = _cut('@[Mara Voss] — "Mara. Greenville, Ohio. I run my family\'s jewelry store." Her chin comes up.\n\n' + other)
    assert shown == other


def test_narration_about_the_cut_name_goes_without_taking_a_kept_quote():
    _closed()
    shown, _ = _cut('@[Mara Voss] — "Mara. Greenville, Ohio. Move your feet." She says her own name like a dare. "Now."')
    assert shown == '@[Mara Voss] — "Move your feet." "Now."'


def test_an_abbreviated_town_goes_with_the_introduction():
    _closed()
    shown, _ = _cut('@[Mara Voss] — "Mara. St. Louis, Missouri. Anyway, move your feet."')
    assert shown == '@[Mara Voss] — "Anyway, move your feet."'


def test_a_first_introduction_is_never_cut():
    assert _cut(REINTRO)[0] == REINTRO


def test_during_the_entrances_and_toast_an_introduction_is_never_cut():
    ch.note_voiced_lines(USER, REINTRO)  # introduced at the door
    for stage in ("entrances", "toast"):
        ch._PREMIERE_ENTRANCE_STAGE[ch._runway_key(USER)] = stage
        assert _cut(REINTRO)[0] == REINTRO


def test_an_introduction_the_player_asked_for_stays():
    _closed()
    for msg in ("Sorry, what was your name again?", "Where are you from?", "So what do you do for a living?", "Tell me about yourself."):
        assert _cut(REINTRO, msg)[0] == REINTRO, msg


def test_a_long_line_said_again_is_the_model_looping():
    ch.note_voiced_lines(USER, _say("Mara Voss", LONG))
    shown, removed = _cut(_say("Mara Voss", "Move over. " + LONG))
    assert shown == _say("Mara Voss", "Move over.") and removed


def test_a_short_signature_said_again_later_is_in_character_and_stays():
    ch.note_voiced_lines(USER, _say("Mara Voss", SHORT))
    ch.note_voiced_lines(USER, _say("Mara Voss", "Pass me that towel."))
    again = _say("Mara Voss", "Listen. " + SHORT)
    assert _cut(again)[0] == again
    assert ch.voice_repeat_findings(USER, again)["repeat"] == [], "no re-ground for a habit"


def test_a_short_signature_back_to_back_or_a_third_time_is_looping():
    ch.note_voiced_lines(USER, _say("Mara Voss", SHORT))  # back to back
    assert SHORT not in _cut(_say("Mara Voss", "Listen. " + SHORT))[0]
    ch._VOICE_LOG.clear(); ch._VOICE_CUT_CLAUSES.clear()
    for line in (SHORT, SHORT, "Pass me that towel."):
        ch.note_voiced_lines(USER, _say("Mara Voss", line))
    assert SHORT not in _cut(_say("Mara Voss", "Listen. " + SHORT))[0]


def test_the_count_is_per_houseguest_and_the_same_reply_twice_is_looping():
    ch.note_voiced_lines(USER, _say("Mara Voss", LONG))
    other = _say("Ava Bunn", LONG)
    assert _cut(other)[0] == other
    ch._VOICE_LOG.clear()
    shown, _ = _cut(_say("Ava Bunn", LONG) + "\n\n" + _say("Ava Bunn", "Hear me. " + LONG))
    assert shown == _say("Ava Bunn", LONG) + "\n\n" + _say("Ava Bunn", "Hear me.")


def test_a_cut_line_is_still_remembered_as_said():
    ch.note_voiced_lines(USER, _say("Mara Voss", LONG))
    for _ in range(6):
        shown, _removed = _cut(_say("Mara Voss", "Move over. " + LONG))
        assert LONG not in shown
        ch.check_voice_repeats(USER, shown)


def test_a_repeat_that_is_a_small_part_of_a_new_sentence_is_not_cut():
    ch.note_voiced_lines(USER, _say("Mara Voss", LONG))
    mixed = _say("Mara Voss", "Like I told you, I'm not in here to come in fourth, which is why tonight when the nominations go up I will walk straight to the head of household and ask for the truth.")
    assert _cut(mixed)[0] == mixed


def test_a_reply_that_is_nothing_but_repeats_is_never_blanked():
    ch.note_voiced_lines(USER, _say("Mara Voss", LONG))
    only = _say("Mara Voss", LONG)
    assert _cut(only)[0] == only


def test_the_held_reply_a_player_gets_has_the_repeat_cut_and_stores_the_same(monkeypatch):
    from test_orw408_sentence_rewrite import CLEAN_A
    from test_orw1235_whole_reply import _run
    from routes import chat_helpers as c
    monkeypatch.setattr(c, "_runway_key", lambda user: "k-orw1151")
    c.note_voiced_lines("x", _say("Ana Reed", LONG))
    from src import agent_loop as al
    kept_rounds, real = [], al._compute_final_metrics

    def spy(*a, **k):
        out = real(*a, **k)
        kept_rounds.append(list(next(x for x in list(a) + list(k.values()) if isinstance(x, list) and x and all(isinstance(i, str) for i in x))))
        return out
    monkeypatch.setattr(al, "_compute_final_metrics", spy)
    shown, _cont, _stored = _run(monkeypatch, [CLEAN_A, "\n\n" + _say("Ana Reed", "Move over. " + LONG)], "")
    assert LONG not in shown and "Move over." in shown and CLEAN_A.strip() in shown
    assert "\n\n".join(x.strip() for x in kept_rounds[-1] if x.strip()).split() == shown.split(), "the rounds a reload paints are what was shown"


def test_an_identical_line_in_an_earlier_round_stays():
    first = _say("Ana Reed", LONG)
    rounds, _ops, _removed = ch.cut_repeated_voice(USER, [first, first + "\n\nThe kettle clicks."], "I sit down.")
    assert rounds == [first, "The kettle clicks."]


@pytest.mark.usefixtures("non_game_text_routing", "zero_clocks_off")
def test_with_the_check_on_it_judges_the_cut_reply_and_the_cut_is_not_a_finding(monkeypatch, caplog):
    import logging
    from test_one_check_wired import _run, _rw
    from test_orw408_sentence_rewrite import CLEAN_A
    from test_orw1249_go_live_loop import _judge
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(ch, "_runway_key", lambda user: "k-orw1151")
    ch.note_voiced_lines("x", _say("Ana Reed", LONG))
    sent = _judge(monkeypatch, flags=("come in fourth",))  # would report the repeat if the judge were shown it
    calls = _rw(monkeypatch, "never used")
    shown, _stored, _extra = _run(monkeypatch, [{"deltas": [CLEAN_A, "\n\n" + _say("Ana Reed", "Move over. " + LONG)]}], owner="orw1151-check")
    assert LONG not in shown and "Move over." in shown and CLEAN_A.strip() in shown and calls == []
    assert sent and not any("come in fourth" in s for s in sent), "the judge reads the reply the player gets"
    line = [r.getMessage() for r in caplog.records if r.getMessage().startswith("[one-check] findings")]
    assert len(line) == 1 and "result=pass" in line[0]


@pytest.mark.usefixtures("non_game_text_routing", "zero_clocks_off")
def test_with_the_check_on_its_rewrite_is_cut_too(monkeypatch):
    from test_one_check_wired import _run, _rw
    from test_orw408_sentence_rewrite import CLEAN_A, TAIL
    from test_orw1249_go_live_loop import WRONG, _judge
    monkeypatch.setattr(ch, "_runway_key", lambda user: "k-orw1151")
    ch.note_voiced_lines("x", _say("Ana Reed", LONG))
    sent = _judge(monkeypatch)
    calls = _rw(monkeypatch, _say("Ana Reed", "Move over. " + LONG))
    shown, _stored, _extra = _run(monkeypatch, [{"deltas": [CLEAN_A, WRONG, TAIL]}], owner="orw1151-rewrite")
    assert len(calls) == 1 and shown.strip() == _say("Ana Reed", "Move over.")
    assert not any("come in fourth" in s for s in sent)

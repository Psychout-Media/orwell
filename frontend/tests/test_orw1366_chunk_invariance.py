"""ORW-1366 (class R5-4): a rule that reads a stream gives the same answer for the same text however the stream is split.

Every invented reply in `_chunk_invariance_corpus` goes through the live game stream path (`_chunk_invariance.run_round`: the production helpers the loop calls per delta, in the loop's order)
as one delta, as one-character deltas, split right after each opening quote mark, inside each title abbreviation and ellipsis, and in many seeded random pieces (1 to 40 characters, so also inside
words). The text the player would be shown and the text that would be stored must be IDENTICAL for every split. A failure prints the shortest failing reply and a minimal split of it.

What the driver cannot run (needs the engine): the scene breaker, outcome guard, headcount, comp-repeat, role-claim, knowledge, presence, confession and player-voice guards and the pre-display check."""
import logging
import random
import re

import pytest

pytestmark = pytest.mark.usefixtures("presence_wall_count_only")  # ORW-1288: these pin the streaming screen's own behaviour (the rule in count mode); the rule is live by default

from _chunk_invariance import run_round
from _chunk_invariance_corpus import CORPUS

SEEDS = (11, 23, 37, 41, 59, 71, 83, 97, 101, 113)
_ABBREV = re.compile(r"\b(?:Mr|Mrs|Ms|Dr)\.")
_OPEN_QUOTE = re.compile(r'(?:(?<=^)|(?<=[\s(\[-]))["“]')
_DOTS = re.compile(r"\.+")


@pytest.fixture(autouse=True)
def _quiet():
    from src import guard_cuts
    logging.disable(logging.CRITICAL)
    yield
    logging.disable(logging.NOTSET)
    guard_cuts.reset_for_tests()


def _cut_at(text, points):
    pts = sorted({p for p in points if 0 < p < len(text)})
    return [text[a:b] for a, b in zip([0] + pts, pts + [len(text)])]


def _random_cuts(text, rng):
    out, i = [], 0
    while i < len(text):
        n = rng.randint(1, 40)
        out.append(text[i:i + n])
        i += n
    return out


def splittings(text, seeds=SEEDS):
    """(label, deltas) for one reply: whole, one character at a time, the named hard places, seeded random."""
    yield "whole", [text]
    yield "1-char", list(text)
    yield "after-open-quote", _cut_at(text, [m.end() for m in _OPEN_QUOTE.finditer(text)])
    yield "inside-open-quote-line", _cut_at(text, [m.end() + 1 for m in _OPEN_QUOTE.finditer(text)])
    yield "inside-abbrev", _cut_at(text, [m.start() + 2 for m in _ABBREV.finditer(text)] + [m.end() for m in _ABBREV.finditer(text)])
    yield "before-dot", _cut_at(text, [m.start() for m in _DOTS.finditer(text)])
    yield "after-dot", _cut_at(text, [m.end() for m in _DOTS.finditer(text)])
    yield "inside-dots", _cut_at(text, [m.start() + 1 for m in _DOTS.finditer(text)])
    yield "inside-aside", _cut_at(text, [m.start() + 1 for m in re.finditer(r"\(\(|\)\)", text)] + [m.end() for m in re.finditer(r"\(\(|\)\)", text)])
    yield "after-stop", _cut_at(text, [m.end() for m in re.finditer(r"[.!?]", text)])
    yield "newline-edge", _cut_at(text, [m.start() for m in re.finditer(r"\n", text)] + [m.end() for m in re.finditer(r"\n", text)])
    for n in (3, 7, 40):
        yield "every-%d" % n, [text[i:i + n] for i in range(0, len(text), n)]
    for seed in seeds:
        yield "random-%d" % seed, _random_cuts(text, random.Random("%s:%s" % (seed, len(text))))


def _shrink(text, deltas, casting, whole):
    """Merge neighbouring deltas while the result still differs from the whole-text answer: a minimal failing split."""
    cur = list(deltas)
    changed = True
    while changed and len(cur) > 2:
        changed = False
        for i in range(len(cur) - 1):
            trial = cur[:i] + [cur[i] + cur[i + 1]] + cur[i + 2:]
            if run_round(trial, casting=casting) != whole:
                cur, changed = trial, True
                break
    return cur


# replies whose shown and stored text legitimately differ for every split (the live path closes an aside / drops stray closers that the raw stored text keeps): unchanged from the base code
SHOWN_DIFFERS_FROM_STORED = {"ooc_aside_open_end", "stray_closers"}


def failures(corpus=CORPUS):
    """[(name, text, label, deltas, whole, got)] for every reply and split whose (shown, stored) differs from the whole-text answer."""
    out = []
    for name, text, casting in corpus:
        whole = run_round([text], casting=casting)
        if name not in SHOWN_DIFFERS_FROM_STORED and whole[0].strip() != whole[1].strip():
            out.append((name, text, "whole (shown != stored)", [text], whole, whole))
            continue
        for label, deltas in splittings(text):
            got = run_round(deltas, casting=casting)
            if got != whole:
                out.append((name, text, label, deltas, whole, got))
                break
    return out


def test_corpus_is_big_enough_and_covers_the_named_shapes():
    assert len(CORPUS) >= 40
    assert len({n for n, _t, _c in CORPUS}) == len(CORPUS)
    text = " ".join(t for _n, t, _c in CORPUS)
    for needle in ("Mrs.", "...", "((", "<tool_call>", "\n- ", "I can't help", "@[", "Let me record"):
        assert needle in text, needle
    assert any(c for _n, _t, c in CORPUS) and any(not c for _n, _t, c in CORPUS)


def test_shown_and_stored_text_do_not_depend_on_how_the_stream_is_split():
    bad = failures()
    if bad:
        name, text, label, deltas, whole, got = min(bad, key=lambda b: len(b[1]))
        casting = next(c for n, _t, c in CORPUS if n == name)
        small = _shrink(text, deltas, casting, whole)
        pytest.fail("%d of %d replies depend on the split (%s). Shortest: %r\n  reply: %r\n  split (%s, minimal): %r\n  whole: %r\n  split gives: %r" % (
            len(bad), len(CORPUS), ", ".join(sorted(b[0] for b in bad)), name, text, label, small, whole, run_round(small, casting=casting)))


# ----- the four shapes of the audit's R3 (invented text) as fixed cases: kept whole however they arrive --------------------------------------------------------------------------------
KEPT_WHOLE = [
    ("echo then comment", '"Fierce." That is a strong answer, and I am writing it down.\n\nWhat made you pick that one?', True),
    ("echo then two comments", '"A quiet one." Good, the house needs one of those. I have it noted.\n\nNext question: who do you annoy first?', True),
    ("quote then narration (game)", '"Not tonight." Dara pushes her plate away and stands. The chair scrapes.\n\nThe lock turns twice.', False),
    ("quote with a title abbreviation", '"Mrs. Hale will not like it." Pia folds her arms. Dr. Lin shrugs.', False),
]


@pytest.mark.parametrize("label,text,casting", KEPT_WHOLE)
def test_a_quote_led_paragraph_with_narration_is_kept_whole_for_every_split(label, text, casting):
    for how, deltas in splittings(text):
        shown, stored = run_round(deltas, casting=casting)
        assert shown == text, (label, how, shown)
        assert stored == text, (label, how, stored)


def test_a_bare_quote_line_is_still_removed_whole_for_every_split():
    """What the seam is for: a paragraph that is only a quotation, no speaker and no narration, goes (the same for every split)."""
    text = '"Dinner is at eight."\n\nThe kettle clicks off in the next room.'
    for how, deltas in splittings(text):
        shown, stored = run_round(deltas)
        assert shown == "The kettle clicks off in the next room.", (how, shown)
        assert stored == "The kettle clicks off in the next room.", (how, stored)


def test_a_bare_quote_line_followed_by_a_narrated_quote_keeps_its_quote_marks_in_the_stored_text():
    text = '"Maybe."\n\n"Maybe is not an answer," says Pia.'
    for how, deltas in splittings(text):
        assert run_round(deltas) == ('"Maybe is not an answer," says Pia.', '"Maybe is not an answer," says Pia.'), how


def test_a_stop_that_ends_a_delta_is_not_a_sentence_end_until_the_next_character_arrives():
    from src import agent_loop as al
    assert al._split_complete_sentences('"Hm.') == ("", '"Hm.')
    assert al._split_complete_sentences('"Hm..') == ("", '"Hm..')
    assert al._split_complete_sentences('"Hm... okay."') == ('"Hm...', ' okay."')
    assert al._split_complete_sentences("One. Two.") == ("One.", " Two.")
    assert al._split_complete_sentences("One.\n") == ("One.\n", "")
    assert al._split_complete_sentences("He was 9.", release_number_dot=True) == ("He was 9.", "")


def test_the_seam_holds_a_quote_led_paragraph_until_it_is_complete_and_never_loses_it():
    from src.speaker_turns import TurnSeam
    seam = TurnSeam()
    assert seam.feed('"Fierce."', '"Fierce."') == ""            # judged at the paragraph end, not by the part that has arrived
    assert seam.feed(" That is strong.", " That is strong.") == ""
    assert seam.feed("\n", "\n") == '"Fierce." That is strong.\n\n'[:-1]
    seam = TurnSeam()
    assert seam.feed('"Fierce."', '"Fierce."') == ""
    assert seam.finish() == ""                                  # a bare quote line at the round's end goes
    seam = TurnSeam()
    seam.feed('"Fierce." That is strong', '"Fierce." That is strong')
    assert seam.release() == '"Fierce." That is strong'
    assert seam.release() == ""


# ----- the production loop itself (engine stubbed, as in the ORW-408 tests): the same reply, delta by delta, gives the same shown and stored text ------------------------------------------------
def _real_loop(monkeypatch, text, deltas):
    import importlib
    t408 = importlib.import_module("test_orw408_sentence_rewrite")
    emitted, _cont, stored, _n = t408._drive(monkeypatch, rounds_scripts=[{"deltas": list(deltas)}], state={"asleep": []}, owner="orw1366-loop")
    return emitted, stored


@pytest.mark.parametrize("label,text", [(k[0], k[1]) for k in KEPT_WHOLE if not k[2]] + [
    ("bare quote line then narration", '"Dinner is at eight."\n\nThe kettle clicks off in the next room.'),
    ("ellipsis in a quote-led line", '"Hm... okay." Ava taps the table... and waits.'),
])
def test_the_production_loop_gives_the_same_text_for_every_split(monkeypatch, label, text):
    whole = _real_loop(monkeypatch, text, [text])
    for how, deltas in splittings(text, seeds=SEEDS[:3]):
        assert _real_loop(monkeypatch, text, deltas) == whole, (label, how)
    if label != "bare quote line then narration":
        assert whole[0] == text
    else:
        assert whole[0] == "The kettle clicks off in the next room."


def test_a_held_quote_led_paragraph_survives_a_pre_display_redo_in_the_shown_and_stored_text(monkeypatch):
    """The pre-display check cuts the stored round to the shown text and continues from it: text the seam is holding is part of both."""
    import importlib
    t408 = importlib.import_module("test_orw408_sentence_rewrite")
    results = []
    for deltas in (['"Fierce." That is fine. ', "Sleeper Role walks into the kitchen. ", "More."], ['"Fierce."', " That is fine. Sleeper Role walks into the kitchen. More."]):
        shown, _cont, stored, _n = t408._drive(monkeypatch, rounds_scripts=[{"deltas": deltas}], redo=" Then it ended.", state=t408.STATE, owner="orw1366-redo", hold_off=True)
        results.append((shown, stored))
    assert results[0] == results[1]
    assert results[0][0] == '"Fierce." That is fine. Then it ended.'
    assert results[0][1] == ['"Fierce." That is fine. Then it ended.']


def test_the_stored_pass_returns_what_the_live_path_showed_for_a_quote_led_paragraph_that_ends_inside_a_quote():
    """review-Y H2: `finish()` replaced the released paragraph with the closing mark, so `wellformed` stored `"`."""
    from src.speaker_turns import wellformed
    text = 'She waits.\n\n"Fierce." She leans in. "Tell me why'
    assert wellformed(text) == text + '"'
    assert wellformed('"Fierce." She leans in. "Tell me why') == '"Fierce." She leans in. "Tell me why"'
    for how, deltas in splittings(text):
        shown, stored = run_round(deltas)
        assert shown == text + '"' and stored == text + '"', (how, shown, stored)


def test_the_last_sentence_of_a_round_is_rewritten_not_deleted_for_every_split(monkeypatch):
    """review-Y H1: the round's last stop used to wait for the flush, which drops a conflicting sentence; the stream-end delta sends it down the mid-loop (rewrite) path."""
    import importlib
    t408 = importlib.import_module("test_orw408_sentence_rewrite")
    def go(deltas):
        extra = {}
        shown, cont, stored, _n = t408._drive(monkeypatch, rounds_scripts=[{"deltas": deltas}], redo=" Then it ended.", state=t408.STATE, owner="orw1366-last", extra=extra)
        return shown, len(cont), stored
    for text in ("The hall is quiet. Sleeper Role walks into the kitchen.", '"Fierce." That is fine. Sleeper Role walks into the kitchen.'):
        whole = go([text])
        assert whole[1] == 1 and whole[0].endswith("Then it ended."), whole
        cut = text.rindex(".")
        first = text[:text.index(". ") + 2]
        for deltas in ([text[:cut], "."], [first, text[len(first):]], [text[:cut + 1], ""], list(text[:12]) + [text[12:]], [text[:20], text[20:cut], "."]):
            assert go([d for d in deltas if d]) == whole, deltas


# ----- composition with the hold (#3573 / ORW-1235): the held seam paragraph is flushed before the check's verdict is used; shown once, stored once, in both modes ------------------------------------
def _hold_run(monkeypatch, deltas, redo, hold):
    import importlib
    w = importlib.import_module("test_orw1235_whole_reply")
    if not hold:
        w._hold_off(monkeypatch)
    return w._run(monkeypatch, deltas, redo)


@pytest.mark.parametrize("hold", [True, False])
def test_a_redo_that_is_one_quote_led_paragraph_is_shown_once(monkeypatch, hold):
    import importlib
    w = importlib.import_module("test_orw1235_whole_reply")
    redo = '"Not tonight." Ana Reed stays by the kettle.'
    shown, cont, stored = _hold_run(monkeypatch, [w.CLEAN_A, w._PHANTOM, w.TAIL], redo, hold)
    assert len(cont) == 1
    assert w._PLAIN not in shown, shown
    assert shown.count("Not tonight.") == 1 and shown.strip().endswith(redo), shown
    assert stored[0].count("Not tonight.") == 1 and stored[0].strip().endswith(redo), stored


@pytest.mark.parametrize("hold", [True, False])
def test_a_conflict_in_the_last_sentence_of_a_held_or_streamed_reply_is_rewritten_not_deleted(monkeypatch, hold):
    import importlib
    w = importlib.import_module("test_orw1235_whole_reply")
    for deltas in ([w.CLEAN_A, "Bo Lane steps in and sits by the window."], [w.CLEAN_A + "Bo Lane steps in and sits by the window", "."], [w.CLEAN_A + "Bo Lane steps in", " and sits by the window."]):
        shown, cont, stored = _hold_run(monkeypatch, deltas, w._REDO, hold)
        assert len(cont) == 1, (hold, deltas, cont)
        assert "Bo Lane" not in shown and w._REDO in shown, (hold, shown)
        assert shown.count(w._REDO) == 1 and stored[0].count(w._REDO) == 1, (hold, shown, stored)

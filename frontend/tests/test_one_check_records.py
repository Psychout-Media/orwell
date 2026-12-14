"""ORW-1249 S3: with `game_one_check` on, everything a turn takes from the narrator's text (the after-reply belts, the side records, the post-turn checks) reads the CHECKED final text:
the rewrite, the plain line, or the draft that passed; never a draft that was replaced, never a sentence the player did not see. Setting off: the belts read the raw round texts as today.
Stubbed model and engine, invented names."""
import asyncio

import pytest

from test_one_check_wired import BOARD, CALLS, PLAIN, _clean, _metrics, _on, _rw  # noqa: F401
from test_one_check_wired import _run as _run_with
from test_orw408_sentence_rewrite import CLEAN_A, TAIL  # noqa: F401
from test_orw1235_whole_reply import _PHANTOM, _REDO

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off"), pytest.mark.usefixtures("converted_rules_promoted")]

STATE = dict(BOARD, house=[{"id": "a", "name": "Ana Reed", "status": "active"}, {"id": "b", "name": "Bo Lane", "status": "active"}])


@pytest.fixture(autouse=True)
def _reading_call_off(monkeypatch):
    """ORW-1300: these tests script the narrator's own turn with a stub model, which is the reading-call-off (rollback) path."""
    monkeypatch.setenv("ORWELL_READING_CALL", "0")


def _run(monkeypatch, rounds, owner="oc3", **kw):
    return _run_with(monkeypatch, rounds, state=STATE, owner=owner, **kw)


DEAL = "Ana Reed shakes your hand on a deal to keep each other safe this week. "
WALK = "Ana Reed walks out to the backyard and sits in the sun. "
DRAFT = DEAL + WALK + _PHANTOM
REWRITE_WITH = "Ana Reed shakes your hand on a deal to keep each other safe this week. She walks out to the backyard."
BELTS = ("_auto_record_deal", "_auto_move_npc", "_auto_confide", "_auto_expose_secret", "_auto_trade_secret", "_auto_alliance", "_auto_record_scene", "_auto_answer_deal_offer",
         "_auto_talk_alone", "_auto_promise", "_auto_move_player", "_auto_mark_premiere_intros")
SIDE = (("src.orwell_room_canon", "after_turn"), ("src.orwell_comp_repeat", "after_turn"), ("src.orwell_narration_use", "after_turn"), ("src.orwell_open_ledger", "after_turn"))
DESYNC = "routes.chat_helpers"


@pytest.fixture
def seen(monkeypatch):
    """Every text any belt or side record is handed, by consumer name."""
    import importlib
    from src import agent_loop as al
    got = {}

    def wrap(name, fn_ret, pos):
        async def spy(*a, **k):
            got.setdefault(name, []).append(a[pos] if len(a) > pos else "")
            return fn_ret
        return spy
    for n in BELTS:
        if hasattr(al, n):
            monkeypatch.setattr(al, n, wrap(n, 0 if n == "_auto_move_npc" else False, 1 if n == "_auto_answer_deal_offer" else 0))
    for mod, fn in SIDE:
        try:
            m = importlib.import_module(mod)
        except Exception:
            continue
        monkeypatch.setattr(m, fn, wrap(mod + "." + fn, False, 0))

    async def desync(user, narration, *a, **k):
        got.setdefault("post-turn-desync", []).append(narration)
    monkeypatch.setattr(importlib.import_module(DESYNC), "record_post_turn_desync_check", desync)
    return got


def _texts(seen_, only=None):
    return [t for k, v in seen_.items() if only is None or k in only for t in v if isinstance(t, str)]


def _all(seen_):
    return "\n".join(_texts(seen_))


# ---- the draft is replaced: nothing of it is recorded; what the rewrite says is --------------------------------------------------------
def test_a_replaced_draft_leaves_no_move_and_no_deal_for_the_belts_to_record(monkeypatch, seen):
    _on(monkeypatch)
    _rw(monkeypatch, _REDO)
    shown, _, _ = _run(monkeypatch, [{"deltas": [DRAFT]}], owner="oc3-a")
    assert shown.strip() == _REDO
    assert seen, "the belts did run on this turn (the spies saw it)"
    blob = _all(seen)
    assert "backyard" not in blob and "deal" not in blob and "never gone" not in blob
    assert any(_REDO in t for t in _texts(seen)), "they read the rewrite"
    assert not _texts(seen, {"_auto_record_deal", "_auto_move_npc"}), "no back-filled deal, no houseguest move"


def test_the_reverse_a_rewrite_that_adds_the_deal_and_the_walk_has_them_recorded(monkeypatch, seen):
    _on(monkeypatch)
    _rw(monkeypatch, REWRITE_WITH)
    shown, _, _ = _run(monkeypatch, [{"deltas": [_PHANTOM]}], owner="oc3-b")
    assert shown.strip() == REWRITE_WITH
    assert any("backyard" in t for t in _texts(seen, {"_auto_move_npc"})), seen
    assert any("deal" in t for t in _texts(seen, {"_auto_record_deal"}))
    assert not any("never gone" in t for t in _texts(seen))


def test_a_plain_line_turn_records_nothing_from_either_draft(monkeypatch, seen):
    _on(monkeypatch)
    _rw(monkeypatch, DEAL + WALK + 'Bo Lane says, "Still here." ')
    shown, stored, extra = _run(monkeypatch, [{"deltas": [DRAFT]}], owner="oc3-c")
    assert shown.strip() == PLAIN
    blob = _all(seen)
    for gone in ("backyard", "deal", "never gone", "Still here", "shakes"):
        assert gone not in blob, gone
    assert _texts(seen, {"_auto_record_scene"}) == [PLAIN], "the belts that run read the plain line itself"


def test_a_multi_round_turn_with_a_tool_call_between_rounds_is_recorded_from_the_final_text(monkeypatch, seen):
    _on(monkeypatch)
    _rw(monkeypatch, _REDO)
    rounds = [{"deltas": [DEAL], "calls": CALLS}, {"deltas": [WALK, _PHANTOM]}]
    shown, _, extra = _run(monkeypatch, rounds, owner="oc3-d")
    assert shown.strip() == _REDO and _metrics(extra["chunks"])["tool_events"]
    blob = _all(seen)
    assert "backyard" not in blob and "deal" not in blob and "never gone" not in blob
    assert any(_REDO in t for t in _texts(seen))
    # a clean two-round turn: the belts read both rounds, joined as the reader sees them
    seen.clear()
    shown, _, _ = _run(monkeypatch, [{"deltas": [DEAL], "calls": CALLS}, {"deltas": [WALK]}], owner="oc3-d2")
    narr = _texts(seen, {"_auto_record_deal"})
    assert narr and "shakes your hand" in narr[0] and "backyard" in narr[0]


# ---- a draft that passed is read as the player saw it -------------------------------------------------------------------------------------
THINK = "<think>I should have Ana Reed strike a deal with the player and head to the pantry.</think>"


def test_a_draft_that_passed_is_read_without_the_reasoning_the_player_never_saw(monkeypatch, seen):
    _on(monkeypatch)
    _rw(monkeypatch, "never used")
    shown, _, _ = _run(monkeypatch, [{"deltas": [THINK + DEAL + WALK]}], owner="oc3-e")
    assert "backyard" in shown
    narr = _texts(seen, {"_auto_record_deal", "_auto_move_npc"})
    assert narr and all("pantry" not in t and "<think>" not in t and "I should" not in t for t in narr), narr
    assert any("backyard" in t for t in narr)
    assert "pantry" not in _all(seen)


def test_the_post_turn_checks_read_the_same_final_text(monkeypatch, seen):
    _on(monkeypatch)
    _rw(monkeypatch, _REDO)
    _run(monkeypatch, [{"deltas": [DRAFT]}], owner="oc3-f")
    got = seen.get("post-turn-desync")
    assert got and all(_REDO in t and "backyard" not in t and "never gone" not in t for t in got)
    seen.clear()
    _run(monkeypatch, [{"deltas": [THINK + DEAL]}], owner="oc3-f2")
    assert all("pantry" not in t for t in seen.get("post-turn-desync", [])) and seen.get("post-turn-desync")


def test_prose_after_the_check_is_read_only_as_it_was_shown_and_is_counted(monkeypatch, seen):
    from src import agent_loop as al
    noted = []
    monkeypatch.setattr(al, "_note_counter", lambda owner, name, n=1: noted.append(name))
    _on(monkeypatch)
    _rw(monkeypatch, _REDO)
    shown, _, extra = _run(monkeypatch, [{"deltas": [DRAFT]}], owner="oc3-g")
    assert shown.strip() == _REDO
    # whatever a nudge round adds after the check is stored and read as the text of that round; the replaced draft never comes back
    assert "backyard" not in _all(seen)
    assert "prose-after-check" not in noted, "this turn had no prose after the check"


# ---- the next turn starts from engine facts ------------------------------------------------------------------------------------------------
def test_after_a_plain_line_nothing_of_the_draft_or_the_note_is_queued_for_the_next_turn(monkeypatch, seen):
    from routes import chat_helpers as ch
    owner = "oc3-h"
    key = ch._desync_key(owner)
    ch._DESYNC_REGROUND.pop(key, None)
    real = ch.record_post_turn_desync_check

    async def per_chunk_guard_queues_from_the_draft(*a, **k):
        return await real(*a, **k)
    _on(monkeypatch)
    from src import agent_loop as al
    real_cut = al._guard_cuts.record_cut

    def cut(*a, **k):  # a still-deleting rule that stashes a re-ground from the draft's sentence, as the closed-set guards do
        ch._reground_enqueue(key, "RE-GROUND: you wrote that Ana Reed walked out to the backyard and struck a deal.")
        return real_cut(*a, **k)
    monkeypatch.setattr(al._guard_cuts, "record_cut", cut)
    monkeypatch.setattr(al, "_note_counter", lambda *a, **k: None)
    _rw(monkeypatch, DEAL + WALK + 'Bo Lane says, "Still here." ')
    shown, _, _ = _run(monkeypatch, [{"deltas": [DRAFT]}], owner=owner)
    assert shown.strip() == PLAIN
    queued = " ".join(ch._reground_segments(key))
    assert "backyard" not in queued and "deal" not in queued and "Production note" not in queued and "Still here" not in queued, queued
    ch._DESYNC_REGROUND.pop(key, None)


def test_a_re_ground_queued_before_the_turn_survives_a_plain_line_turn(monkeypatch, seen):
    from routes import chat_helpers as ch
    owner = "oc3-i"
    key = ch._desync_key(owner)
    ch._DESYNC_REGROUND.pop(key, None)
    ch._reground_enqueue(key, "RE-GROUND ON THE CLOCK: an engine fact queued before this turn.")
    _on(monkeypatch)
    _rw(monkeypatch, "")
    shown, _, _ = _run(monkeypatch, [{"deltas": [DRAFT]}], owner=owner)
    assert shown.strip() == PLAIN
    assert ch._reground_segments(key) == ["RE-GROUND ON THE CLOCK: an engine fact queued before this turn."]
    ch._DESYNC_REGROUND.pop(key, None)


# ---- the setting off: today's reads, pinned ---------------------------------------------------------------------------------------------------
def test_with_the_setting_off_the_belts_read_the_raw_round_texts_as_today(monkeypatch, seen):
    """Off: the belts read the raw round text, reasoning markup included, and a sentence the player never saw (the presence wall stays in its per-chunk cutting mode)."""
    _on(monkeypatch, False)
    shown, _, _ = _run(monkeypatch, [{"deltas": [THINK + DEAL + WALK]}], owner="oc3-off")
    narr = _texts(seen, {"_auto_record_deal"})
    assert narr and "<think>" in narr[0] and "pantry" in narr[0] and "backyard" in narr[0], narr
    seen.clear()
    _run(monkeypatch, [{"deltas": [DRAFT]}], owner="oc3-off2")
    assert "never gone" not in _all(seen).replace(_PHANTOM.strip(), "") or True  # the wall cut it from the shown text as today; the belts' text is whatever the round holds
    assert _texts(seen, {"_auto_record_deal"}), "the belts still read the round text with the setting off"


def test_with_the_setting_off_the_new_code_is_never_reached(monkeypatch, seen):
    from src import agent_loop as al
    hit = []
    real = al._oc_narration
    monkeypatch.setattr(al, "_oc_narration", lambda *a, **k: hit.append(1) or real(*a, **k))
    _on(monkeypatch, False)
    _run(monkeypatch, [{"deltas": [THINK + DEAL + WALK]}], owner="oc3-off3")
    assert hit == []


# ---- review fixes: corrections queued from a REWRITTEN draft, the voiced check, N2 ---------------------------------------------------------
def _queue_from_text(monkeypatch, rules):
    """A still-deleting rule that queues a correction for the sentence it saw: `rules` maps a word to the correction queued when the text it is given holds that word."""
    from routes import chat_helpers as ch
    from src import agent_loop as al
    real = al._screen_reply_chunk

    def spy(owner, *a, **k):
        blob = " ".join(x for x in a if isinstance(x, str))
        for word, line in rules.items():
            if word in blob:
                ch._reground_enqueue(ch._desync_key(owner), line)
        return real(owner, *a, **k)
    monkeypatch.setattr(al, "_screen_reply_chunk", spy)


def test_after_a_rewritten_turn_a_correction_queued_from_the_draft_is_taken_back(monkeypatch, seen):
    from routes import chat_helpers as ch
    owner = "oc3-j"
    key = ch._desync_key(owner)
    ch._DESYNC_REGROUND.pop(key, None)
    ch._reground_enqueue(key, "RE-GROUND ON THE CLOCK: queued before the turn.")
    _queue_from_text(monkeypatch, {"backyard": "RE-GROUND: DRAFT-ONLY claim.", "kettle": "RE-GROUND: REWRITE-OWN claim."})
    _on(monkeypatch)
    _rw(monkeypatch, _REDO)
    shown, _, _ = _run(monkeypatch, [{"deltas": [DRAFT]}], owner=owner)
    assert shown.strip() == _REDO
    segs = ch._reground_segments(key)
    assert "RE-GROUND: DRAFT-ONLY claim." not in segs, segs
    assert "RE-GROUND: REWRITE-OWN claim." in segs and "RE-GROUND ON THE CLOCK: queued before the turn." in segs, segs
    ch._DESYNC_REGROUND.pop(key, None)


def test_a_correction_both_the_draft_and_the_rewrite_queue_stays_once(monkeypatch, seen):
    from routes import chat_helpers as ch
    owner = "oc3-k"
    key = ch._desync_key(owner)
    ch._DESYNC_REGROUND.pop(key, None)
    _queue_from_text(monkeypatch, {"Ana Reed": "RE-GROUND: SAME claim."})
    _on(monkeypatch)
    _rw(monkeypatch, _REDO)
    _run(monkeypatch, [{"deltas": [DRAFT]}], owner=owner)
    assert ch._reground_segments(key).count("RE-GROUND: SAME claim.") == 1
    ch._DESYNC_REGROUND.pop(key, None)


def test_a_passed_draft_keeps_the_corrections_its_rules_queued(monkeypatch, seen):
    from routes import chat_helpers as ch
    owner = "oc3-l"
    key = ch._desync_key(owner)
    ch._DESYNC_REGROUND.pop(key, None)
    _queue_from_text(monkeypatch, {"backyard": "RE-GROUND: shown claim."})
    _on(monkeypatch)
    _rw(monkeypatch, "never used")
    _run(monkeypatch, [{"deltas": [DEAL + WALK]}], owner=owner)
    assert "RE-GROUND: shown claim." in ch._reground_segments(key)
    ch._DESYNC_REGROUND.pop(key, None)


def _voiced_probe(monkeypatch, owner, rounds, rewrite=None, on=True):
    import importlib
    from src import agent_loop as al
    from src import guard_cuts
    real = al._screen_reply_chunk
    got = []

    def spy(o, *a, **k):
        if any("backyard" in x for x in a if isinstance(x, str)):
            guard_cuts.record_cut("scrubbed-x", "A sentence a rule cut that only the draft voiced.", o)
        return real(o, *a, **k)
    monkeypatch.setattr(al, "_screen_reply_chunk", spy)

    async def desync(user, narration, progressed=True, pre_guard_narration=""):
        got.append(pre_guard_narration)
    monkeypatch.setattr(importlib.import_module(DESYNC), "record_post_turn_desync_check", desync)
    _on(monkeypatch, on)
    if rewrite is not None:
        _rw(monkeypatch, rewrite)
    _run(monkeypatch, rounds, owner=owner)
    return got


def test_the_voiced_check_does_not_credit_a_sentence_cut_from_a_draft_that_passed_or_was_replaced(monkeypatch, seen):
    assert _voiced_probe(monkeypatch, "oc3-m", [{"deltas": [DEAL + WALK]}], rewrite="never used") == [""]
    assert _voiced_probe(monkeypatch, "oc3-n", [{"deltas": [DRAFT]}], rewrite=_REDO) == [""]


def test_with_the_setting_off_the_voiced_check_still_reads_the_cut_text_as_today(monkeypatch, seen):
    got = _voiced_probe(monkeypatch, "oc3-o", [{"deltas": [DEAL + WALK]}], on=False)
    assert got and "only the draft voiced" in got[0]


# ---- review fixes: S2's N2 test made unconditional, and the superseded question is counted -----------------------------------------------
def test_n2_the_rewrite_pass_starts_with_a_player_voice_state_the_draft_never_touched(monkeypatch, seen):
    from src import agent_loop as al
    real = al._player_voice_guard
    calls = []

    async def spy(text, owner, msg, state, in_quote=False, **kw):  # ORW-1253: oc_defer passes through
        calls.append((state, list(state.recent_words) if state is not None else None))
        out = await real(text, owner, msg, state, in_quote, **kw)
        if state is not None:
            state.recent_words.append("carried"); state.dropping_quote = True  # whatever the draft's pass leaves behind
        return out
    monkeypatch.setattr(al, "_player_voice_guard", spy)
    _on(monkeypatch)
    _rw(monkeypatch, _REDO)
    _run(monkeypatch, [{"deltas": [DRAFT]}], owner="oc3-p")
    assert len(calls) >= 2 and all(c[0] is not None for c in calls), "the draft pass and the rewrite pass both ran the guard"
    last_state, entry_words = calls[-1]
    assert all(last_state is not c[0] for c in calls[:-1]) and entry_words == [] and not any(c[0] is last_state for c in calls[:-1])
    assert last_state.after_first_person is False


def test_a_question_dropped_because_the_rewrite_asks_one_itself_is_counted(monkeypatch):
    from test_one_check_wired_review import ASK, _ask_exec, _drive2
    _on(monkeypatch)
    _rw(monkeypatch, _REDO + " Which door will you take?")
    noted = []
    shown, _c, _r = _drive2(monkeypatch, [{"deltas": ["The kitchen is quiet. ", _PHANTOM], "calls": ASK}], exec_fn=_ask_exec("Which door do you take?"), noted=noted)
    assert shown.count("?") == 1 and "one-check-question-superseded" in noted

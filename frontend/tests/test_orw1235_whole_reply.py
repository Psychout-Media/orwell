"""ORW-1235 (hold until checked, owner ruling 2026-12-01): during a game turn nothing of the narrator's prose reaches the player until the whole reply has passed the check. A reply that places
an absent houseguest is never delivered: it is written again once from fresh state, and a second failure becomes a short plain line from the engine's facts. The delivered text is what is stored.
One setting turns the hold off (streaming as before). A houseguest who SPEAKS a line is present; one only talked about inside someone else's quoted speech is not. Stubbed model, invented names."""
import pytest

pytestmark = pytest.mark.usefixtures("presence_wall_count_only")  # ORW-1288: these pin the streaming screen's own behaviour (the rule in count mode); the rule is live by default
import json
import logging

from test_a2_presence_wall import _house, _state
from test_orw408_sentence_rewrite import CLEAN_A, TAIL, _drive, _rewrite_on  # noqa: F401

_BOARD = _state("living-room", present=["Ana Reed"], house=_house(active=["Ana Reed", "Bo Lane"]))
_PHANTOM = 'Bo Lane says, "I was never gone." '
_REDO = "Ana Reed tops up the kettle. She hums to herself."
_PLAIN = "Ana Reed is the only one here with you right now."


@pytest.fixture(autouse=True)
def _reading_call_off(monkeypatch):
    """ORW-1300: these tests script the narrator's own turn with a stub model, which is the reading-call-off (rollback) path."""
    monkeypatch.setenv("ORWELL_READING_CALL", "0")


def _hold_off(monkeypatch):
    from src import settings as st
    real = st.get_setting
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: False if k == "game_hold_until_checked" else real(k, d))


def _run(monkeypatch, scripts, redo, rounds=None, extra=None):
    from src import orwell_engine as oe

    async def board(user=None, timeout=None):
        return dict(_BOARD)
    monkeypatch.setattr(oe, "get_game_state", board)
    extra = {} if extra is None else extra
    _, cont, stored, _ = _drive(monkeypatch, rounds_scripts=rounds or [{"deltas": scripts}], redo=redo, state=_BOARD, extra=extra)
    return _shown(extra["chunks"]), cont, stored


def _frames(chunks):
    out = []
    for i, c in enumerate(chunks):
        if not c.startswith("data: ") or "[DONE]" in c:
            continue
        try:
            d = json.loads(c[6:])
        except Exception:
            continue
        if isinstance(d, dict):
            out.append((i, d))
    return out


def _prose_frames(chunks):
    return [d for _, d in _frames(chunks) if ("delta" in d and not d.get("thinking")) or d.get("type") in ("reply_replace", "realign_body")]


def _shown(chunks):
    """What the player's bubble holds: deltas only (no client event may swap or re-render text the player already read)."""
    frames = _prose_frames(chunks)
    assert not [f for f in frames if "type" in f], "no reply_replace / realign_body: nothing is shown that later has to be swapped"
    return "".join(f.get("delta") or "" for f in frames)


# (a) nothing of the prose reaches the client before the check completes
def test_a_clean_reply_is_held_and_delivered_whole_in_one_piece(monkeypatch):
    extra = {}
    shown, cont, stored = _run(monkeypatch, [CLEAN_A, "Rain taps the glass. ", TAIL], "", extra=extra)
    assert len(_prose_frames(extra["chunks"])) == 1, "the reply arrives whole, not sentence by sentence"
    assert shown.strip() == (CLEAN_A + "Rain taps the glass. " + TAIL).strip() and cont == [] and stored[0] == shown.strip()
    fr = _frames(extra["chunks"])
    i_delta = next(i for i, d in fr if "delta" in d)
    i_metrics = next(i for i, d in fr if d.get("type") == "metrics")
    assert i_delta < i_metrics, "the whole reply is delivered before the turn's metrics"


def test_the_first_draft_never_reaches_the_client(monkeypatch):
    extra = {}
    _run(monkeypatch, [CLEAN_A, _PHANTOM, TAIL], _REDO, extra=extra)
    assert not any(CLEAN_A.strip() in c or "never gone" in c for c in extra["chunks"]), "no sentence of the failed draft is ever sent"


# (b) a first reply that places an absent houseguest is never delivered; the redo is delivered whole and stored
def test_the_redo_is_delivered_whole_and_is_what_is_stored(monkeypatch):
    shown, cont, stored = _run(monkeypatch, [CLEAN_A, _PHANTOM, TAIL], _REDO)
    assert shown.strip() == _REDO
    assert len(cont) == 1 and "Only Ana Reed is in the room with the player" in cont[0][-1]["content"]
    assert stored[0] == shown.strip()


def test_a_phantom_staged_in_the_narration_is_still_caught(monkeypatch):
    shown, cont, _ = _run(monkeypatch, ["Bo Lane steps in and sits by the window. ", TAIL], _REDO)
    assert "Bo Lane" not in shown and len(cont) == 1 and shown.strip() == _REDO


def test_the_turn_bookkeeping_records_the_hold(monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    _run(monkeypatch, [CLEAN_A, _PHANTOM, TAIL], _REDO)
    line = [r.getMessage() for r in caplog.records if "[held-reply]" in r.getMessage()]
    assert len(line) == 1 and "held=1 redo=1 fallback=0" in line[0] and "first_token_s=" in line[0] and "delivered_s=" in line[0]


# (c) a second failure delivers the plain line
def test_a_second_failure_delivers_a_short_plain_line_from_the_engine_facts(monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    shown, cont, stored = _run(monkeypatch, [CLEAN_A, _PHANTOM, TAIL], 'Bo Lane says, "Still here." ' + _REDO)
    assert shown.strip() == _PLAIN and len(cont) == 1 and stored[0] == shown.strip()
    assert any("fallback=1" in r.getMessage() for r in caplog.records if "[held-reply]" in r.getMessage())


def test_an_empty_redo_also_delivers_the_plain_line(monkeypatch):
    shown, cont, _ = _run(monkeypatch, [CLEAN_A, _PHANTOM, TAIL], "")
    assert shown.strip() == _PLAIN


# (d) the reviewer's split-quote speaker is caught; a houseguest only mentioned inside another's quoted speech is not
def test_an_absent_houseguest_speaking_a_split_quoted_line_is_caught(monkeypatch):
    split = 'Ana Reed pours the tea. "I was never gone. I was right here," Bo Lane says, "the whole night." '
    shown, cont, _ = _run(monkeypatch, [split, TAIL], _REDO)
    assert "Bo Lane" not in shown and "never gone" not in shown and len(cont) == 1 and shown.strip() == _REDO


def test_the_detector_reads_the_carried_quote_state():
    from routes import chat_helpers as c
    facts = {"evicted": [], "active_offscene": ["Bo Lane"], "adjacent": [], "exempt": []}
    fc = c._first_name_counts({"Bo Lane", "Ana Reed"})
    assert c._sentence_stages_absent_npc(' I was right here," Bo Lane says, "the whole night."', facts, fc, quote_before='"') == "Bo Lane"
    assert c._sentence_stages_absent_npc(' Please," Bo says, "you look tired."', facts, fc, quote_before='"') == "Bo Lane"
    assert c._sentence_stages_absent_npc(' Bo Lane sits upstairs," Ana Reed says.', facts, fc, quote_before='"') is None
    assert c._sentence_stages_absent_npc('"Bo Lane sits upstairs," Ana Reed says.', facts, fc) is None
    assert c._sentence_stages_absent_npc('Ana Reed says, "Bo Lane said he was leaning on the counter."', facts, fc) is None
    assert c._sentence_stages_absent_npc('Bo Lane sits down.', facts, fc) == "Bo Lane"
    assert c._sentence_stages_absent_npc('"I was never gone," Bo says.', facts, fc) == "Bo Lane"
    assert c._sentence_stages_absent_npc('@[Bo Lane] — "I am here."', facts, fc) == "Bo Lane"


def test_someone_next_door_talked_about_in_quotes_is_not_a_placement():
    from routes import chat_helpers as c
    facts = {"evicted": [], "active_offscene": [], "adjacent": ["Bo Lane"], "exempt": []}
    fc = c._first_name_counts({"Bo Lane", "Ana Reed"})
    assert c._sentence_stages_absent_npc('"Bo sits on the stairs most nights," Ana Reed says.', facts, fc) is None
    assert c._sentence_stages_absent_npc('Ana Reed says, "Bo leans on the counter all day."', facts, fc) is None
    assert c._sentence_stages_absent_npc('Bo leans on the counter.', facts, fc) == "Bo Lane"
    assert c._sentence_stages_absent_npc('"Morning," Bo says.', facts, fc) == "Bo Lane"


def test_a_mention_inside_quoted_speech_is_delivered_without_a_redo(monkeypatch):
    talk = '"Bo Lane sits upstairs most nights," Ana Reed says. '
    shown, cont, _ = _run(monkeypatch, [CLEAN_A, talk, TAIL], _REDO)
    assert cont == [] and "Bo Lane sits upstairs" in shown and TAIL.strip() in shown


# (e) a redo whose first draft began with a tagged speaker line is delivered intact (fresh speaker-turn state)
def test_a_tagged_speaker_phantom_as_the_first_chunk_still_delivers_the_redo(monkeypatch):
    shown, cont, stored = _run(monkeypatch, ['@[Bo Lane] — "I was never gone." ', TAIL], _REDO)
    assert shown.strip() == _REDO and len(cont) == 1 and stored[0] == _REDO


def test_a_tagged_speaker_phantom_after_a_paragraph_break_still_delivers_the_redo(monkeypatch):
    shown, cont, stored = _run(monkeypatch, [CLEAN_A, '\n\n@[Bo Lane] — "I was never gone." ', TAIL], _REDO)
    assert shown.strip() == _REDO and len(cont) == 1 and stored[0] == _REDO


# review MEDIUM 5: a round with a tool call keeps nothing of the failed draft either
def test_a_tool_round_with_a_phantom_delivers_nothing_of_the_failed_draft(monkeypatch):
    calls = [{"name": "advanceGame", "arguments": "{}"}]
    extra = {}
    shown, cont, stored = _run(monkeypatch, None, _REDO, rounds=[{"deltas": [CLEAN_A, _PHANTOM, TAIL], "calls": calls}, {"deltas": ["The morning moves on."]}], extra=extra)
    assert CLEAN_A.strip() not in shown and "Bo Lane" not in shown and "The morning moves on." in shown
    assert extra["runs"] == ["advanceGame"] and cont == []
    assert CLEAN_A.strip() not in "".join(stored)


# (f) with the setting off, streaming behaves as on main
def test_with_the_hold_off_prose_streams_and_the_redo_continues_the_shown_text(monkeypatch):
    _hold_off(monkeypatch)
    extra = {}
    shown, cont, stored = _run(monkeypatch, [CLEAN_A, _PHANTOM, TAIL], _REDO, extra=extra)
    frames = _prose_frames(extra["chunks"])
    assert frames[0]["delta"].strip() == CLEAN_A.strip() and len(frames) >= 2, "prose streams sentence by sentence"
    assert shown.strip() == (CLEAN_A + _REDO).strip() and stored[0] == shown.strip(), "main's keep-and-continue redo"


def test_with_the_hold_off_a_clean_reply_streams_in_pieces(monkeypatch):
    _hold_off(monkeypatch)
    extra = {}
    shown, _, _ = _run(monkeypatch, [CLEAN_A, "Rain taps the glass. ", TAIL], "", extra=extra)
    assert len(_prose_frames(extra["chunks"])) >= 2 and shown.strip() == (CLEAN_A + "Rain taps the glass. " + TAIL).strip()


# ── REVIEW-J ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _route_text(chunks):
    """What the chat route accumulates and saves: non-thinking deltas, plus its round break at each `agent_step` (ORW-153), plus a realign_body that carries text."""
    text = ""
    for _, d in _frames(chunks):
        if "delta" in d and "type" not in d and not d.get("thinking"):
            text += d["delta"] or ""
        elif d.get("type") == "agent_step" and text and not text.endswith(("\n", " ")):
            text += "\n\n"
        elif d.get("type") == "realign_body" and d.get("text"):
            text = d["text"]
    return text


def _s2a(monkeypatch, beat):
    """Force the round-end overclaim belt: the draft's 'takes the top spot tonight' sentence is ungrounded; the engine-truth beat replaces it."""
    import types
    from routes import chat_helpers as ch

    async def enforce(owner, narration, tools=None):
        return types.SimpleNamespace(action="replaced" if "takes the top spot tonight" in (narration or "") else "none", text=beat)

    async def strip(user, body, tools=None):
        import re
        parts = re.split(r"(?<=[.!?])\s+", body or "")
        kept = [p for p in parts if "takes the top spot tonight" not in p]
        return " ".join(kept), len(kept) != len(parts)
    monkeypatch.setattr(ch, "enforce_grounded_draft", enforce)
    monkeypatch.setattr(ch, "strip_ungrounded_closed_set", strip)


def test_a_made_up_outcome_is_corrected_in_the_held_reply_never_blanked(monkeypatch):
    _s2a(monkeypatch, "The house is still waiting on the competition.")
    extra = {}
    _run(monkeypatch, ["Ana Reed takes the top spot tonight. ", "She grins."], "", extra=extra)
    text = _route_text(extra["chunks"])
    assert "takes the top spot tonight" not in text and "She grins." in text and "The house is still waiting on the competition." in text


def test_the_held_reply_is_never_empty(monkeypatch):
    import asyncio
    from src import agent_loop as al
    from src import predisplay_check as pc
    monkeypatch.setattr(pc, "_fresh_state", lambda owner: (dict(_BOARD), False))
    h = al._HeldReply("u1235")

    async def go():
        out = []
        for e in ('data: {"delta": "Ana Reed nods."}\n\n', 'data: {"type": "realign_body", "beat": ""}\n\n', 'data: {"type": "_held", "discard": "Ana Reed nods."}\n\n',
                  "data: [DONE]\n\n"):
            out += await h.feed(e)
        return out
    out = asyncio.get_event_loop().run_until_complete(go())
    assert _route_text(out).strip() == _PLAIN


def test_a_two_round_turn_reads_the_same_held_and_streamed(monkeypatch):
    calls = [{"name": "advanceGame", "arguments": "{}"}]
    rounds = [{"deltas": ["Ana Reed nods. ", "I'll make this official."], "calls": calls}, {"deltas": ["Everything's on file."]}]
    held, off = {}, {}
    _run(monkeypatch, None, "", rounds=[dict(r) for r in rounds], extra=held)
    _hold_off(monkeypatch)
    _run(monkeypatch, None, "", rounds=[dict(r) for r in rounds], extra=off)
    assert _route_text(held["chunks"]) == _route_text(off["chunks"])
    assert "official.\n\nEverything's on file." in _route_text(held["chunks"])


def test_a_three_sentence_quote_that_mentions_an_absent_houseguest_is_not_a_placement(monkeypatch):
    talk = 'Ana Reed leans on the counter. "I saw Bo Lane this morning. Bo Lane sits upstairs most nights. He hates the kitchen," she says. '
    shown, cont, _ = _run(monkeypatch, [talk, TAIL], _REDO)
    assert cont == [] and "Bo Lane sits upstairs most nights." in shown


def test_a_three_part_line_spoken_by_an_absent_houseguest_is_caught(monkeypatch):
    spoken = 'Ana Reed pours the tea. "I was never gone. I was right here. Ask anyone," Bo Lane says. '
    shown, cont, _ = _run(monkeypatch, [spoken, TAIL], _REDO)
    assert len(cont) == 1 and "Bo Lane" not in shown and shown.strip() == _REDO


def test_the_detector_reads_the_middle_of_a_long_quotation_as_speech():
    from routes import chat_helpers as c
    facts = {"evicted": [], "active_offscene": ["Bo Lane"], "adjacent": [], "exempt": []}
    fc = c._first_name_counts({"Bo Lane", "Ana Reed"})
    assert c._sentence_stages_absent_npc(" Bo Lane sits upstairs most nights.", facts, fc, quote_before='"') is None
    assert c._sentence_stages_absent_npc(" Bo Lane sits upstairs most nights.", facts, fc) == "Bo Lane"


# ── REVIEW-J second pass: the reply is released only before the turn's metrics, after every belt that can alter it ─────────────────────────────────
def test_a_token_capped_turn_delivers_the_corrected_outcome(monkeypatch):
    _s2a(monkeypatch, "The house is still waiting on the competition.")
    extra = {}
    _run(monkeypatch, None, "", rounds=[{"deltas": ["Ana Reed takes the top spot tonight. ", "She grins."], "finish": "length"}], extra=extra)
    assert any('"truncated"' in c for c in extra["chunks"])
    text = _route_text(extra["chunks"])
    assert "takes the top spot tonight" not in text and "She grins." in text and "The house is still waiting on the competition." in text
    assert len(_prose_frames(extra["chunks"])) == 1


def test_a_round_capped_turn_delivers_the_corrected_outcome(monkeypatch):
    _s2a(monkeypatch, "The house is still waiting on the competition.")
    calls = [{"name": "advanceGame", "arguments": "{}"}]
    extra = {}
    rounds = [{"deltas": ["Ana Reed takes the top spot tonight. ", "She grins."], "calls": calls}, {"deltas": [], "calls": calls}, {"deltas": [], "calls": calls}]
    _run(monkeypatch, None, "", rounds=rounds, extra=extra)
    assert any('"rounds_exhausted"' in c for c in extra["chunks"])
    text = _route_text(extra["chunks"])
    assert "takes the top spot tonight" not in text and "She grins." in text and "The house is still waiting on the competition." in text


def test_an_empty_token_capped_turn_never_glues_two_lines(monkeypatch):
    extra = {}
    _run(monkeypatch, None, "", rounds=[{"deltas": [], "finish": "length"}], extra=extra)
    frames = _prose_frames(extra["chunks"])
    text = _route_text(extra["chunks"])
    assert len(frames) == 1 and text.strip()
    assert not (_PLAIN in text and text.strip() != _PLAIN), "the plain line is only ever the whole reply, never glued to another line"


def test_a_closed_set_excision_in_the_held_reply_writes_a_ledger_line(monkeypatch):
    """ORW-1259 with ORW-1235: the held round-end belt removes words from the reply, so it is a cut like any other: one ledger line (rule and characters, never the text)."""
    import asyncio
    from src import agent_loop as al
    from src import guard_cuts
    from routes import chat_helpers as ch
    guard_cuts.reset_for_tests()
    original = "Ana Reed takes the top spot tonight. She grins."

    async def strip(user, text, tools):
        return "She grins.", True

    monkeypatch.setattr(ch, "strip_ungrounded_closed_set", strip)
    h = al._HeldReply("u1235-ledger")
    h.text = original

    async def go():
        await h.feed('data: {"type": "realign_body", "beat": ""}\n\n')
    asyncio.get_event_loop().run_until_complete(go())
    assert h.text == "She grins."
    snap = guard_cuts.ledger_snapshot("u1235-ledger")
    assert snap["realign-excision"]["cuts"] == 1 and snap["realign-excision"]["chars"] == len(original) - len("She grins.")


# ── ORW-1352: a hard-fact check (an asleep houseguest who speaks) redoes the WHOLE held reply too, never a kept prefix plus a continuation ─────────────────
_ASLEEP_BOARD = dict(_BOARD, asleep=[{"name": "Bo Lane"}])
_OPEN = "Ana Reed wipes down the counter. "
_SPOKEN = 'Bo Lane says, "Morning, everyone." '


def test_a_hard_fact_conflict_under_the_hold_replaces_the_whole_reply(monkeypatch):
    extra = {}
    _, cont, stored, _ = _drive(monkeypatch, rounds_scripts=[{"deltas": [_OPEN, _SPOKEN, TAIL]}], redo=_REDO, state=_ASLEEP_BOARD, extra=extra)
    shown = _shown(extra["chunks"])
    assert "Bo Lane says" not in shown
    assert _OPEN.strip() not in shown, "the kept prefix of the failed draft is never glued in front of the redo"
    assert shown.strip() == _REDO and len(cont) == 1
    assert "".join(stored).strip() == shown.strip(), "the delivered text is the stored text"


def test_a_question_cut_re_voice_under_the_hold_replaces_the_first_draft(monkeypatch):
    """ORW-1352: the second in-turn re-voice (a guard cut a question to the player) is not glued after the first draft: the delivered text is the second voice alone."""
    from src import guard_cuts
    calls = {"n": 0}

    def once(owner=None):
        calls["n"] += 1
        return calls["n"] == 2  # the first read is the turn start clearing a stale flag
    monkeypatch.setattr(guard_cuts, "take_question_cut", once)
    monkeypatch.setattr(guard_cuts, "heavy_cut", lambda *a, **k: False)
    extra = {}
    _, _cont, stored, _ = _drive(monkeypatch, rounds_scripts=[{"deltas": ["Ana Reed stares at the wall. "]}, {"deltas": ["Ana Reed asks what you want to do."]}], redo="", state=_BOARD, extra=extra)
    shown = _shown(extra["chunks"])
    assert calls["n"] >= 1, "the question-cut flag was never read"
    assert shown.strip() == "Ana Reed asks what you want to do.", shown
    assert "stares at the wall" not in shown
    assert len(_prose_frames(extra["chunks"])) == 1

"""ORW-1235: when the presence check trips and the reply is redone, the player sees ONE whole clean reply (the redo replaces the first draft, never a kept fragment plus a stitched
continuation); a redo that is wrong again becomes a short plain line from the engine's facts, never a cut reply; a houseguest merely TALKED ABOUT inside quoted speech is not a placement. Stubbed model, invented names."""
import json

from test_a2_presence_wall import _house, _state
from test_orw408_sentence_rewrite import CLEAN_A, TAIL, _drive, _rewrite_on  # noqa: F401

_BOARD = _state("living-room", present=["Ana Reed"], house=_house(active=["Ana Reed", "Bo Lane"]))
_PHANTOM = 'Bo Lane says, "I was never gone." '
_REDO = "Ana Reed tops up the kettle. She hums to herself."


def _run(monkeypatch, scripts, redo):
    from src import orwell_engine as oe

    async def board(user=None, timeout=None):
        return dict(_BOARD)
    monkeypatch.setattr(oe, "get_game_state", board)
    extra = {}
    emitted, cont, stored, _ = _drive(monkeypatch, rounds_scripts=[{"deltas": scripts}], redo=redo, state=_BOARD, extra=extra)
    return _shown(extra["chunks"]), cont, stored


def _shown(chunks):
    """What the player's bubble holds at the end: deltas append; a reply_replace event swaps the last `drop` characters for `text`."""
    shown = ""
    for c in chunks:
        if not c.startswith("data: ") or "[DONE]" in c:
            continue
        try:
            d = json.loads(c[6:])
        except Exception:
            continue
        if d.get("type") == "reply_replace":
            shown = shown[:len(shown) - int(d.get("drop") or 0)] + (d.get("text") or "")
        else:
            shown += d.get("delta", "") or ""
    return shown


def test_the_redo_replaces_the_whole_first_draft(monkeypatch):
    shown, cont, stored = _run(monkeypatch, [CLEAN_A, _PHANTOM, TAIL], _REDO)
    assert shown.strip() == _REDO
    assert "kitchen" not in shown and "Bo Lane" not in shown and TAIL.strip() not in shown
    assert len(cont) == 1 and "Only Ana Reed is in the room with the player" in cont[0][-1]["content"]
    assert stored[0] == shown.strip()


def test_a_phantom_staged_in_the_narration_is_still_caught(monkeypatch):
    shown, cont, _ = _run(monkeypatch, ["Bo Lane steps in and sits by the window. ", TAIL], _REDO)
    assert "Bo Lane" not in shown and len(cont) == 1 and shown.strip() == _REDO


def test_a_second_failure_shows_a_short_plain_line_from_the_engine_facts(monkeypatch):
    shown, cont, stored = _run(monkeypatch, [CLEAN_A, _PHANTOM, TAIL], 'Bo Lane says, "Still here." ' + _REDO)
    assert shown.strip() == "Ana Reed is the only one here with you right now."
    assert len(cont) == 1 and stored[0] == shown.strip()


def test_an_empty_redo_also_shows_the_plain_line(monkeypatch):
    shown, cont, _ = _run(monkeypatch, [CLEAN_A, _PHANTOM, TAIL], "")
    assert shown.strip() == "Ana Reed is the only one here with you right now."


def test_a_mention_inside_quoted_speech_is_not_a_placement(monkeypatch):
    talk = '"Bo Lane sits upstairs most nights," Ana Reed says. '
    shown, cont, _ = _run(monkeypatch, [CLEAN_A, talk, TAIL], _REDO)
    assert cont == [] and "Bo Lane sits upstairs" in shown and TAIL.strip() in shown


def test_the_detector_reads_narration_not_quoted_mentions():
    from routes import chat_helpers as c
    facts = {"evicted": [], "active_offscene": ["Bo Lane"], "adjacent": [], "exempt": []}
    fc = c._first_name_counts({"Bo Lane", "Ana Reed"})
    assert c._sentence_stages_absent_npc('"Bo Lane sits upstairs," Ana Reed says.', facts, fc) is None
    assert c._sentence_stages_absent_npc('Ana Reed says, "Bo Lane said he was leaning on the counter."', facts, fc) is None
    assert c._sentence_stages_absent_npc('Bo Lane sits down.', facts, fc) == "Bo Lane"
    assert c._sentence_stages_absent_npc('@[Bo Lane] — "I am here."', facts, fc) == "Bo Lane"

"""ORW-1305 (TC-4.6): an out-of-character NOTE is told apart by where it sits. An edge note is a separable artefact, stripped when the rest is a whole reply; an in-prose note goes to the
one check's rewrite once its rule is promoted; until then the stream scrub cuts exactly the note's span, never the sentence or quote around it (today's scrub left `mug." she asks.`).
Roles and invented names only."""
import asyncio
import random

import pytest

import src.agent_tools  # noqa: F401  (import order: agent_tools before tool_schemas/routes)
from src import ooc_artefact as oa

SCENE = 'Ana Reed sets down her mug. "You coming to the yard?" she asks.'
NOTE = "(Planning: call recordInteraction next)"
MID = 'Ana Reed sets down her mug. ' + NOTE + ' "You coming to the yard?" she asks.'


# ---- criterion 2 (unit) -----------------------------------------------------------------------------------------------------------------------------

def test_criterion_2_a_trailing_note_is_stripped_and_the_rest_is_the_whole_scene():
    out, stripped, inside = oa.strip_edge_notes(SCENE + " " + NOTE)
    assert out == SCENE and stripped == 1 and inside == 0


def test_criterion_2_the_same_note_inside_a_paragraph_goes_to_the_rewrite():
    out, stripped, inside = oa.strip_edge_notes(MID)
    assert out == MID and stripped == 0 and inside == 1
    assert [MID[n.start:n.end].strip() for n in oa.in_prose_notes(MID)] == [NOTE]


def test_a_leading_note_before_the_scene_is_an_artefact_too():
    assert oa.strip_edge_notes("[note to self: check the board] " + SCENE)[0] == SCENE


def test_an_edge_note_whose_strip_would_not_leave_a_whole_reply_stays_for_the_check():
    t = 'Ana Reed turns and says, "Wait for (Planning: call advanceGame next)'
    assert oa.strip_edge_notes(t)[1] == 0 and oa.in_prose_notes(t)


def test_today_the_scrub_leaves_no_hole_it_cuts_the_note_only():
    from src import agent_loop as al
    assert al._scrub_game_leak(MID, game=True) == SCENE
    assert al._scrub_game_leak(SCENE + " " + NOTE, game=True) == SCENE


def test_stage_directions_and_ordinary_brackets_are_never_notes():
    for t in ("She laughs (quietly) and the room settles [pause].", 'He shrugs. "(It is fine.)"', "The vote (the second this week) is tomorrow.", "Ana Reed (the HOH) nods."):
        assert not oa.find_notes(t), t


def test_a_bare_tool_call_in_brackets_is_a_note():
    assert oa.find_notes("(advanceGame) The lights dim.") and oa.find_notes("The lights dim. [recordInteraction(withIds=3)]")


# ---- criterion 4: no strip leaves a reply ending mid-sentence or with an orphan speaker tag (200 fixtures) -----------------------------------------

POOL = [
    "The kitchen is quiet.", "Ana Reed sets down her mug.", "Somebody laughs by the pool.", "The lights hum overhead.", "Bo Lane stretches and yawns.",
    '"You coming to the yard?" Ana Reed asks.', '"Not yet," Bo Lane says.', "The clock on the wall ticks on.", "A door shuts somewhere upstairs.",
]
TAGGED = ['@[Ana Reed] - "Sit down." She waits.', '@[Bo Lane] - "Fine." He shrugs and sits.']
NOTES = [NOTE, "[note to self: check the board]", "(advanceGame)", "(Tool call: getGameState())", "[OOC: keep it short]", "(next step: recordInteraction)"]


def _fixture(rng):
    paras = []
    for _ in range(rng.randint(1, 3)):
        if rng.random() < 0.3:
            paras.append(rng.choice(TAGGED))
        else:
            paras.append(" ".join(rng.choice(POOL) for _ in range(rng.randint(1, 4))))
    base = "\n\n".join(paras)
    words = base.split(" ")
    for _ in range(rng.randint(1, 3)):
        where = rng.choice(("start", "end", "inside"))
        note = rng.choice(NOTES)
        if where == "start":
            words.insert(0, note)
        elif where == "end":
            words.append(note)
        else:
            ends = [i + 1 for i, w in enumerate(words[:-1]) if w.endswith((".", '."', "?", '?"'))]
            words.insert(rng.choice(ends) if ends else len(words), note)
    return base, " ".join(words)


def test_criterion_4_no_strip_leaves_a_broken_reply_over_200_fixtures():
    from src import agent_loop as al
    rng = random.Random(1305)
    for i in range(200):
        base, t = _fixture(rng)
        assert oa.is_whole_reply(base), base
        stripped, n, _inside = oa.strip_edge_notes(t)
        assert oa.is_whole_reply(stripped) or (n == 0 and stripped == t), (i, t, stripped)
        cut, _ = oa.cut_notes(t)
        assert oa.is_whole_reply(cut) and not oa.find_notes(cut), (i, t, cut)
        scrubbed = al._scrub_game_leak(t, game=True)
        assert oa.is_whole_reply(scrubbed) and not oa.find_notes(scrubbed), (i, t, scrubbed)


def test_is_whole_reply_rejects_the_broken_shapes():
    for bad in ('Ana Reed sets down her mug." she asks.', "Ana Reed sets down her", "@[Ana Reed] -", 'He says, "Wait.', "she asks."):
        assert not oa.is_whole_reply(bad), bad


# ---- the one check rule ------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def _registry():
    from src import one_check
    one_check.reset_registry()
    yield
    one_check.reset_registry()


def test_the_rule_counts_an_in_prose_note_and_not_a_strippable_edge_note(_registry):
    from src import one_check
    from src.one_check_rules import planning_note, register_all
    register_all()
    assert one_check.rule_mode(planning_note.RULE) == one_check.MODE_COUNT

    def run(t):
        ctx = one_check.CheckContext("o-1305", "game", reader=lambda o: {"phase": "social", "beatSeq": 2})
        return [(c.rule, c.sentence) for c in asyncio.run(one_check.run_check(ctx, t)).counted if c.rule == "planning-note"]
    assert run(MID) == [("planning-note", NOTE)]
    assert not run(SCENE + " " + NOTE)


# ---- the real loop with a stub narrator, the rule promoted --------------------------------------------------------------------------------------------

def _loop(monkeypatch, deltas, rewrite_reply):
    from src import one_check
    from src.one_check_rules import planning_note, register_all
    from test_one_check_wired import _on, _rw
    from test_one_check_wired_review import _drive2
    one_check.reset_registry()
    real = planning_note.register

    def reg():
        real()
        one_check.RULE_MODES[planning_note.RULE] = one_check.MODE_FINDING
    monkeypatch.setattr(planning_note, "register", reg)
    register_all()  # registered before the turn streams, as after any earlier turn
    _on(monkeypatch)
    calls = _rw(monkeypatch, rewrite_reply)
    try:
        shown, _chunks, _ = _drive2(monkeypatch, [{"deltas": deltas}])
    finally:
        one_check.reset_registry()
    return shown, calls


@pytest.mark.usefixtures("non_game_text_routing", "zero_clocks_off")
def test_promoted_a_trailing_note_is_stripped_and_the_scene_passes_unrewritten(monkeypatch):
    shown, calls = _loop(monkeypatch, ["The kitchen is quiet. ", "Ana Reed sets down her mug. " + NOTE], "unused")
    assert not calls and "Planning" not in shown and "sets down her mug." in shown, (calls, shown)


@pytest.mark.usefixtures("non_game_text_routing", "zero_clocks_off")
def test_promoted_a_note_inside_the_prose_sends_the_reply_to_the_rewrite(monkeypatch):
    shown, calls = _loop(monkeypatch, ["The kitchen is quiet. ", MID], "Ana Reed sets down her mug and heads for the yard.")
    assert len(calls) == 1 and "Planning" not in shown and "heads for the yard" in shown, (calls, shown)


@pytest.mark.usefixtures("non_game_text_routing", "zero_clocks_off")
@pytest.mark.parametrize("text,want", [
    (MID, 'Ana Reed sets down her mug. "You coming to the yard?" she asks.'),
    ('Ana Reed sets down her mug. ' + NOTE + ' She smiles.', "Ana Reed sets down her mug. She smiles."),
])
def test_count_mode_through_the_real_loop_the_note_goes_and_no_hole_is_left(monkeypatch, text, want):
    from src import one_check
    from test_one_check_wired import _on, _rw
    from test_one_check_wired_review import _drive2
    one_check.reset_registry()
    _on(monkeypatch)
    calls = _rw(monkeypatch, "unused")
    shown, _chunks, _ = _drive2(monkeypatch, [{"deltas": ["The kitchen is quiet. ", text]}])
    assert not calls and shown.strip() == "The kitchen is quiet. " + want, shown

"""ORW-1288 (TC-2.11) criterion 1: no module calls a narration-driven NPC-move path. Presence changes only through the engine; a narrated arrival or departure nobody called for is a failure of the
one check (the presence wall is a live rule) and the reply is written again. The paths are gone: the post-reply NPC-move extraction (belt `auto-move-npc`) and its gate, the scene-reconcile moves, and
the companion re-seat from the narration. Source pins: each pattern below was the card's call site and must match nothing now (it failed on main before the removal)."""
import pathlib
import re

FE = pathlib.Path(__file__).resolve().parents[1]
# (what, the pattern of its definition or call), searched over every front-end source file
PATHS = [
    ("the post-reply NPC-move extraction (belt auto-move-npc)", r"_auto_move_npc\b|_move_npc_extract\b|\"auto-move-npc\""),
    ("the NPC-move wire gate (belt-want-npc-move)", r"want_npc_move\b|belt-want-npc-move"),
    ("the scene-reconcile moves", r"_sr\.reconcile\(|def reconcile\(|should_reconcile"),
    ("the companion re-seat from narration", r"\"companion-reseat\""),
]


def _sources():
    for p in sorted(FE.rglob("*.py")):   # every front-end source file, tests and the virtualenv aside
        rel = p.relative_to(FE).parts
        if rel[0] in ("tests", ".venv", "venv", "node_modules"):
            continue
        yield p, p.read_text(encoding="utf-8")


def _calls():
    out = []
    for what, pat in PATHS:
        for p, src in _sources():
            if re.search(pat, src):
                out.append(f"{what}: {p.relative_to(FE)}")
    return out


def test_no_module_calls_a_narration_driven_npc_move_path():
    assert _calls() == []


def test_the_pins_still_match_the_shapes_they_name():
    """A rename must not turn the pin above into a silent pass: each pattern matches its own old shape."""
    shapes = ["x = await _auto_move_npc(a)", "y = _move_npc_extract(a)", 'z = "auto-move-npc"', "if want_npc_move(a):", 'k = "belt-want-npc-move"', "await _sr.reconcile(u)", "def reconcile(u):",
              "if should_reconcile(u):", '_note_belt(o, "companion-reseat")']
    for _what, pat in PATHS:   # every alternative of every pattern is matched by its own shape
        assert sum(bool(re.search(pat, sh)) for sh in shapes) >= 1, pat
    for sh in shapes:
        assert any(re.search(pat, sh) for _w, pat in PATHS), sh


def test_the_removed_callables_are_not_defined_anywhere():
    """The pins above read source text; this one reads the live modules, so a rename of a removed call site cannot make them pass silently."""
    import importlib
    al = importlib.import_module("src.agent_loop")
    gates = importlib.import_module("src.agent_gates")
    sr = importlib.import_module("src.scene_reconcile")
    assert not any(hasattr(al, n) for n in ("_auto_move_npc", "_move_npc_extract"))
    assert not hasattr(gates, "want_npc_move") and not hasattr(sr, "reconcile")


def test_the_companion_update_made_by_the_loop_moves_nobody_from_the_narration():
    src = (FE / "src" / "agent_loop.py").read_text(encoding="utf-8")
    assert "_oc.update(owner, _extract_last_user_message(messages) or \"\", _turn_narration_full, reseat=False)" in src


def test_an_arrival_names_the_subject_not_a_mention_of_them():
    from routes.chat_helpers import _arrival_staged as a
    assert a("Bo Lane walks in from the kitchen.", "Bo Lane") and a("Bo Lane enters.", "Bo Lane")
    for mention in ("Bo Lane's name comes up again.", "Bo Lane's photo appears on the memory wall.", "Bo Lane joins the alliance.", "Bo Lane stepped up."):
        assert not a(mention, "Bo Lane"), mention


def test_a_nearby_houseguest_walking_into_the_players_room_is_caught_though_the_sentence_names_where_they_came_from():
    from routes.chat_helpers import _arrival_staged_unique as a
    assert a("Bo Lane walks in from the kitchen.", "Bo Lane", {"bo": 1})


def test_an_outward_phrase_is_not_an_arrival():
    from routes.chat_helpers import _arrival_staged as a
    assert not a("Bo Lane walks out of the kitchen.", "Bo Lane") and not a("Bo Lane walks from the kitchen.", "Bo Lane")

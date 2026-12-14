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
    for sub in ("src", "routes"):
        for p in sorted((FE / sub).rglob("*.py")):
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
    for _what, pat in PATHS:
        assert re.search(pat, "x = await _auto_move_npc(a)\nwant_npc_move(\nawait _sr.reconcile(u)\n_note_belt(o, \"companion-reseat\")\n")


def test_the_companion_update_made_by_the_loop_moves_nobody_from_the_narration():
    src = (FE / "src" / "agent_loop.py").read_text(encoding="utf-8")
    assert "_oc.update(owner, _extract_last_user_message(messages) or \"\", _turn_narration_full, reseat=False)" in src

"""ORW-1288 (TC-2.11) criterion 1, pinned as a STRICT xfail: no module may call the narration-driven NPC-move paths. They are REMOVED only after the one check (`game_one_check`) is live and a 40-turn dev season
reads check-caught unauthorised presence under 5% of turns with none shown (the card's removal gate; the BDD Auditor's 12-04 note). Until then this test documents the removal list and fails on today's main on purpose;
when the removal lands the xfail must come off (strict). Nothing here changes behaviour."""
import pathlib
import re

import pytest

FE = pathlib.Path(__file__).resolve().parents[1]
# (what, where it is defined, the pattern of a call)
PATHS = [
    ("the post-reply NPC-move extraction (belt auto-move-npc)", "src/agent_loop.py", r"await _auto_move_npc\("),
    ("the NPC-move wire gate (belt-want-npc-move)", "src/agent_loop.py", r"_gates\.want_npc_move\("),
    ("the scene-reconcile moves", "routes/chat_helpers.py", r"_sr\.\w+\("),
    ("the companion re-seat from narration", "src/agent_loop.py", r'_note_belt\(owner, "companion-reseat"\)'),
]


def _calls():
    out = []
    for what, rel, pat in PATHS:
        src = (FE / rel).read_text(encoding="utf-8")
        if re.search(pat, src):
            out.append(what)
    return out


@pytest.mark.xfail(strict=True, reason="ORW-1288: removal is gated on the one check being live and a 40-turn dev season under 5% check-caught unauthorised presence (ORW-1245 / TC-4.1)")
def test_no_module_calls_a_narration_driven_npc_move_path():
    assert _calls() == []


def test_the_removal_list_is_still_the_cards_list():
    """The pin above is only honest while it names real call sites: each pattern must still match today, so a rename cannot turn the strict xfail into a silent pass."""
    assert len(_calls()) == len(PATHS), _calls()

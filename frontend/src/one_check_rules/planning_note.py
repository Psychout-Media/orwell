"""ORW-1305 (TC-4.6): a bracketed planning or tool note INSIDE the prose is a rule of the one check, fact kind `out-of-character` (content-free), COUNT mode.

`planning-note`: the notes `ooc_artefact.in_prose_notes` finds (prose on both sides, or an edge note whose strip would not leave a whole reply). Edge notes are stripped before the check
runs (agent_loop `_oc_check`), and only while this rule is promoted; until then the stream scrub cuts every note by its own span (never the sentence or quote around it). Promoted, an
in-prose note is a finding: one rewrite, re-checked, else the plain line (TC-4.2)."""
from __future__ import annotations

from src import one_check

RULE = "planning-note"
RULES = (RULE,)


def planning_note_hits(text, snap, ctx):
    from src import ooc_artefact as oa
    t = text or ""
    return [one_check.Hit(n, (x.start, x.end), t[x.start:x.end].strip(), source=()) for n, x in enumerate(oa.in_prose_notes(t), 1)]


def register() -> None:
    one_check.register_rule(RULE, "out-of-character", planning_note_hits, mode=one_check.MODE_COUNT)

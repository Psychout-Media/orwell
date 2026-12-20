"""ORW-1249: the rule adapters of the one check. Each adapter CALLS an existing predicate (never a copy of its pattern) and turns what it reports into `one_check.Hit` records; the frame
reads the engine value for the correction from the snapshot. To add a rule: write `<name>.py` with `register()` (see `presence.py`), add it to `_MODULES`, and list its mode in
`one_check.RULE_MODES` (unlisted = count)."""
from __future__ import annotations

_MODULES = ("predisplay", "presence", "scene", "outcome", "time", "roles", "counts", "fact_judge", "overclaim", "knowledge", "knowledge_paraphrase", "player_voice", "out_of_character", "must_voice", "planning_note", "canon_judge", "speech_clock", "narration_time", "persona_judge", "repeat_reply", "finale_crown")


def register_all() -> None:
    """Register every adapter (idempotent: a rule name registers over itself)."""
    import importlib
    for m in _MODULES:
        importlib.import_module(f"src.one_check_rules.{m}").register()

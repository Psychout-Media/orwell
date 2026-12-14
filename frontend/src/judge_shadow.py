"""ORW-1309 (TC-4.9): the removal gate for the after-the-fact faithfulness judge, as a measurement. With the judge in shadow (non-production default, see `faithfulness_mode`), each
slip it reports on the turn is counted, and counted again as UNCAUGHT when the one check found nothing of the same family on that same turn. The season report gives the uncaught count per
family; the card's gate is that every judge verdict hand review calls correct was also caught by the one check, so the gate reads 0 once the reviewed ones are removed.
Counts only: a family name and a number, never text."""
from __future__ import annotations

#: the judge's dimension -> the one-check fact kinds that cover it
FAMILIES = {
    "board": ("presence", "outcome", "count", "result", "schedule", "bed"),
    "time": ("part-of-day", "clock", "asleep", "speech-clock"),
    "leak": ("knowledge",),
    "persona": ("persona",),
    "omission": ("must-voice",),
}


def caught_by_one_check(dimension: str, counters: dict) -> bool:
    """True when the turn's one-check counters (`one-check-found:<rule>` / `one-check-counted:<rule>`) name a rule of the judge dimension's family."""
    from src import one_check
    kinds = FAMILIES.get(dimension)
    if not kinds:
        return False
    for k in counters:
        for prefix in ("one-check-found:", "one-check-counted:"):
            if k.startswith(prefix) and one_check.rule_kind(k[len(prefix):]) in kinds:
                return True
    return False


def note_slip(owner, dimension: str) -> None:
    """Count one shadow slip, and one uncaught slip when the one check did not also find that family this turn. Never raises."""
    try:
        from src import orwell_sync_ledger as led
        from src.one_check_rules import register_all
        register_all()
        d = str(dimension)[:16]
        led.note_counter(owner, "judge-slip:" + d)
        if not caught_by_one_check(d, led.this_turn_counters(owner)):
            led.note_counter(owner, "judge-uncaught:" + d)
    except Exception:  # failsoft-ok: accounting only
        pass

"""One check, slice S5 (ORW-1249, TC-4.1 outcome family): a sentence that claims a closed-set board outcome (a win, an eviction, a nomination, a veto use, a vote tally) or stages a houseguest
as on the block is judged against the ENGINE, never by its words alone (TC-4.3): the claim is a finding only when the engine's board, read through the same verifiers the pre-emission guard uses
(`chat_helpers._narration_claims_outcome` against the turn's starting signature and the live one; `_sentence_names_wrong_nominee` against the committed nominees), does not back it. A sentence
that merely matches the words of a claim the engine does back is not a hit.

Both rules enter in COUNT mode (the plan: a rule is promoted to a finding one at a time, on a labelled precision of at least 90%). While a rule counts, the pre-emission guard keeps cutting the
sentence exactly as before; once it is a finding, the guard leaves the sentence to the check (`defers_to_check`), and the chyron rail, which drops every claim of a covered kind on its words
alone, stops with it. With `game_one_check` off none of this runs.

Reads: none. The board is the beat signature built from the check's one snapshot (as the scene adapter builds it) and the turn's starting signature already in memory; with either missing,
nothing is a hit (the same fail-open as the guard). Nothing is queued, ledgered or cut here. The scene breaker (S4) asks the same verifiers of whole scenes; this family asks them of each
sentence, as the guard does, so the two can count the same sentence while both are in count mode."""
from __future__ import annotations

from src import one_check

RULE = "outcome-claim"
NOMINEE_RULE = "nominee-status"
RULES = (RULE, NOMINEE_RULE)


def _sentences(text: str) -> "list[tuple[int, int, str]]":
    """[(sentence_no from 1, offset, sentence)] by the pre-display splitter (the one the other adapters number by)."""
    from src import predisplay_check as pd
    out, off = [], 0
    for i, part in enumerate(pd._parts(text), 1):
        out.append((i, off, part))
        off += len(part)
    return out


def _signatures(snap, ctx):
    """(before, live) beat signatures: the turn's starting one (already in memory) and the board built from the check's snapshot (`scene.live_signature`, no read). Either may be None."""
    from routes import chat_helpers as ch
    from src.one_check_rules.scene import live_signature
    return ch._LAST_BEAT_SIG.get(ch._desync_key(ctx.owner)), live_signature(snap)


def outcome_hits(text: str, snap: dict, ctx):
    from routes import chat_helpers as ch
    cand = [(i, off, s) for i, off, s in _sentences(text) if s.strip() and (ch._sentence_has_closed_set_claim(s) or ch._sentence_has_chyron_covered_claim(s))]
    if not cand:
        return []
    before, live = _signatures(snap, ctx)
    if not before or not live:
        return []
    out = []
    for i, off, s in cand:
        if ch._narration_claims_outcome(s, before, live):
            out.append(one_check.Hit(i, (off, off + len(s)), s.strip(), source=("ceremony", "eviction")))
    return out


def nominee_hits(text: str, snap: dict, ctx):
    from routes import chat_helpers as ch
    cand = [(i, off, s) for i, off, s in _sentences(text) if s.strip() and ch._sentence_has_nominee_status(s)]
    if not cand:
        return []
    sig = ch._LAST_BEAT_SIG.get(ch._desync_key(ctx.owner))
    if not sig or not str(sig.get("phase") or "").lower().startswith(ch._NOMINEE_GUARD_PHASES):
        return []
    noms, active = sig.get("nomNames") or [], sig.get("activeNames") or []
    if len(noms) < 2 or not active:
        return []
    return [one_check.Hit(i, (off, off + len(s)), s.strip(), key="nominees", source=("ceremony",)) for i, off, s in cand if ch._sentence_names_wrong_nominee(s, noms, active, sig.get("hohName"))]


def defers_to_check(rule: str) -> bool:
    """True when the check judges this family instead of the pre-emission guard: the rule is registered and promoted to a finding. Count mode (the default) keeps today's cut."""
    if rule not in one_check.registered_rules():  # ORW-1249 S10: the first turn after a start streams before check_turn registers the rules; register them so a promoted rule is seen
        from src.one_check_rules import register_all
        kept = dict(one_check.RULE_MODES)  # a mode already set stands: registering never demotes a rule
        register_all()
        one_check.RULE_MODES.update(kept)
    return rule in one_check.registered_rules() and one_check.rule_mode(rule) == one_check.MODE_FINDING


def register() -> None:
    one_check.register_rule(RULE, "outcome", outcome_hits, mode=one_check.MODE_COUNT)
    one_check.register_rule(NOMINEE_RULE, "outcome", nominee_hits, mode=one_check.MODE_COUNT)

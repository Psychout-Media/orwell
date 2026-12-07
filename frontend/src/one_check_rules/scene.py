"""One-check adapter for the scene circuit-breaker (ORW-1249 S4): CALLS `chat_helpers.scene_break_verdict` (the breaker's own verifiers, as a pure function) on the WHOLE reply against the
check's one snapshot. Nothing is cut, ledgered, queued or streak-counted. Two rules: `scene-breaker` (an engine-answered contradiction by the narrator: the finding) and
`scene-breaker-unanswered` (always count: a pattern with no engine answer, a claim only inside a character's quoted speech)."""
from __future__ import annotations

from src import one_check

RULE = "scene-breaker"
RULE_UNANSWERED = "scene-breaker-unanswered"
_SOURCE = ("ceremony", "eviction", "house", "phase")


def live_signature(snap):
    """The board the breaker reads (a beat signature), built from the check's snapshot alone (no read). None when the snapshot lacks the house or the phase."""
    from routes import chat_helpers as ch
    if not isinstance(snap, dict) or not isinstance(snap.get("house"), list) or not snap.get("phase"):
        return None
    cer = snap.get("ceremony") if isinstance(snap.get("ceremony"), dict) else {}
    status = {"hoh": cer.get("hoh"), "nominees": cer.get("nominees") or [], "veto": cer.get("veto") or {}, "phase": snap.get("phase")}
    return ch._beat_signature(status, snap)


def _claims(text, snap, ctx):
    """No turn-start board (ORW-1525): that is the configuration the passing C.2 run measured. With one, "it did not move this turn" flags true standing facts and questions; a claimed move is the fact judge's."""
    from routes import chat_helpers as ch
    return ch.scene_break_verdict(text, None, live_signature(snap))


def _hits(claims):
    return [one_check.Hit(i, c.span, c.sentence, key=c.fact_key, source=_SOURCE) for i, c in claims]


def scene_hits(text, snap, ctx):
    v = _claims(text, snap, ctx)
    if not isinstance(v, str):
        n = sum(1 for c in v if c.kind == "roster")
        if n:  # ORW-1382: every roster-form finding is counted by rule name in the cut ledger's would-cut tally (never the text)
            from src import guard_cuts
            guard_cuts.record_would_cut("scene-roster-claim", n, getattr(ctx, "owner", None))
    return [] if isinstance(v, str) else _hits((i, c) for i, c in enumerate(v, 1) if c.answered and not c.in_speech)


def unanswered_hits(text, snap, ctx):
    from routes import chat_helpers as ch
    v = _claims(text, snap, ctx)
    if isinstance(v, str):  # the board is unreadable: the first sentence that carries a closed-set claim is counted, nothing is judged
        return [one_check.Hit(i, (m.start(), m.end()), m.group(0).strip(), source=_SOURCE) for i, m in enumerate(ch._SENTENCE_UNIT_RE.finditer(text), 1) if m.group(0).strip() and ch._scene_break_gate(m.group(0))][:1]
    return _hits((i, c) for i, c in enumerate(v, 1) if not (c.answered and not c.in_speech))


def register() -> None:
    one_check.register_rule(RULE, "outcome", scene_hits, mode=one_check.MODE_COUNT)  # acts when named in `game_one_check_go_live_rules` (the default)
    one_check.register_rule(RULE_UNANSWERED, "outcome", unanswered_hits, mode=one_check.MODE_COUNT)

"""One-check adapter for the pre-display hard facts: calls `predisplay_check.conflict_details` sentence by sentence over the WHOLE reply (a sentence that conflicts is not added to the running
text, as `drop_conflicting_sentences` does) against the check's one snapshot. One rule per fact class, so a finding carries the class's whitelisted correction. A fact id this table does not
list (the alliance/deal/roster claim facts, any future id) goes to `predisplay-other`, which is COUNT mode: only a listed id can ever be a finding."""
from __future__ import annotations

from src import claim_commit, one_check
from src import predisplay_check as pd

# fact id -> the TC-4.1 class its correction is built from. Deals and meetings are content-free (hidden state).
KIND = {
    pd.FACT_ASLEEP: "asleep", pd.FACT_SLEEPER_ROOM: "asleep", pd.FACT_CLOCK: "clock", pd.FACT_PART_OF_DAY: "part-of-day", pd.FACT_TIME_JUMP: "part-of-day", pd.FACT_BED_WORD: "bed",
    pd.FACT_SCHEDULE: "schedule", pd.FACT_EVENT_ROOM: "schedule", pd.FACT_EVENT_SPEAKER: "schedule", pd.FACT_VETO: "outcome", pd.FACT_EVICTEE: "outcome", pd.FACT_PLAYER_ROOM: "room-claim", claim_commit.CLAIM_BED: "bed-claim",
    pd.FACT_DEAL: "knowledge", pd.FACT_MEETING: "knowledge",
}
KINDS = ("asleep", "clock", "part-of-day", "bed", "schedule", "outcome", "presence", "knowledge", "bed-claim", "room-claim")
OTHER = "other"
COMMIT_FACTS = ("claim-bed", "player-room")  # the facts ORW-1156's claim commit answers by running the player's own request through the engine (ORW-1299: unbacked, they are findings: the bed or the room is as the engine holds it)


def scan_facts(text: str, snap: dict, owner, skip=()) -> "list[tuple[int, int, str, pd.Conflict]]":
    """[(sentence_no, offset, sentence, Conflict)] for every conflicting sentence, by the same running-text rule as `drop_conflicting_sentences`. Empty when the pre-display check is off."""
    if not pd.predisplay_rewrite_enabled():  # the kill switch (ORWELL_PREDISPLAY_CHECK / _REWRITE) still stops pre-display rewrites
        return []
    from src.zero_clocks import zero_clocks_on
    zc, kept, off, out = zero_clocks_on(), "", 0, []
    for i, part in enumerate(pd._parts(text), 1):
        hits = [c for c in pd.conflict_details(kept + part, snap, zero_clocks=zc, owner=owner) if c.fact not in skip]
        if hits and part.strip():
            out.extend((i, off, part, c) for c in hits)
        else:
            kept += part
        off += len(part)
    return out


def _scan(text: str, snap: dict, ctx) -> "list[tuple[int, int, str, str]]":
    """[(sentence_no, offset, sentence, fact kind or OTHER)]. Cached on the context per text (the rules share one pass)."""
    cache = ctx.__dict__.setdefault("_pd_scan", {})
    if text not in cache:
        cache[text] = [(i, off, part, KIND.get(c.fact, OTHER)) for i, off, part, c in scan_facts(text, snap, ctx.owner, tuple(getattr(ctx, "skip_facts", ())))]
    return cache[text]


def _rule(kind: str):
    def fn(text: str, snap: dict, ctx):
        seen = set()
        for no, off, sent, k in _scan(text, snap, ctx):
            if k == kind and no not in seen:
                seen.add(no)
                yield one_check.Hit(no, (off, off + len(sent)), sent.strip(), source=("predisplay",))
    return fn


def register() -> None:
    for k in KINDS:
        one_check.register_rule("predisplay-" + k, k, _rule(k), mode=one_check.MODE_COUNT)  # count until promoted: the streaming pre-display withhold and redo keep acting
    one_check.register_rule("predisplay-" + OTHER, "result", _rule(OTHER), mode=one_check.MODE_COUNT)

"""One-check adapter for the pre-display hard facts: calls `predisplay_check.conflict_details` sentence by sentence over the WHOLE reply (a sentence that conflicts is not added to the running
text, as `drop_conflicting_sentences` does) against the check's one snapshot. One rule per fact class, so a finding carries the class's whitelisted correction."""
from __future__ import annotations

from src import one_check
from src import predisplay_check as pd

# fact id -> the TC-4.1 class its correction is built from. Deals and meetings are content-free (hidden state); an id not listed (the claim-commit facts) is a content-free "result".
KIND = {
    pd.FACT_ASLEEP: "asleep", pd.FACT_SLEEPER_ROOM: "asleep", pd.FACT_CLOCK: "clock", pd.FACT_PART_OF_DAY: "part-of-day", pd.FACT_TIME_JUMP: "part-of-day", pd.FACT_BED_WORD: "bed",
    pd.FACT_SCHEDULE: "schedule", pd.FACT_EVENT_ROOM: "schedule", pd.FACT_EVENT_SPEAKER: "schedule", pd.FACT_VETO: "outcome", pd.FACT_EVICTEE: "outcome", pd.FACT_PLAYER_ROOM: "presence",
    pd.FACT_DEAL: "knowledge", pd.FACT_MEETING: "knowledge",
}
KINDS = ("asleep", "clock", "part-of-day", "bed", "schedule", "outcome", "presence", "knowledge", "result")


def _scan(text: str, snap: dict, ctx) -> "list[tuple[int, int, str, str]]":
    """[(sentence_no, offset, sentence, fact kind)] for every sentence that conflicts. Cached on the context per text (the nine rules share one pass)."""
    cache = ctx.__dict__.setdefault("_pd_scan", {})
    if text in cache:
        return cache[text]
    from src.zero_clocks import zero_clocks_on
    skip, zc, kept, off, out = tuple(getattr(ctx, "skip_facts", ())), zero_clocks_on(), "", 0, []
    for i, part in enumerate(pd._parts(text), 1):
        hits = [c for c in pd.conflict_details(kept + part, snap, zero_clocks=zc, owner=ctx.owner) if c.fact not in skip]
        if hits and part.strip():
            out.extend((i, off, part, KIND.get(c.fact, "result")) for c in hits)
        else:
            kept += part
        off += len(part)
    cache[text] = out
    return out


def _rule(kind: str):
    def fn(text: str, snap: dict, ctx):
        seen = set()
        for no, off, sent, k in _scan(text, snap, ctx):
            if k == kind and (no, k) not in seen:
                seen.add((no, k))
                yield one_check.Hit(no, (off, off + len(sent)), sent.strip(), source=("predisplay",))
    return fn


def register() -> None:
    for k in KINDS:
        one_check.register_rule("predisplay-" + k, k, _rule(k), mode=one_check.MODE_FINDING)

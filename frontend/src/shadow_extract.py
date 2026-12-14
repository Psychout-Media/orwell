"""ORW-1299 (TC-3.11): the removal gate for the after-reply extractors, as a measurement. With the dev setting ``game_shadow_extractors`` on (or ``ORWELL_SHADOW_EXTRACTORS=1``),
each extractor still in the loop runs in SHADOW: it asks its model question as it does today, but the engine write it would have made is not sent; it is counted instead
(`intercept`). The four extractors already removed (player move, talk-alone, promise, deal and offer answer) are measured by ONE read-only question after the reply (`read_turn`).
A miss is an extractor proposing a commit the reading call did not propose on a turn the reading really read. Counts only: names and numbers, never text. Production leaves the
setting off (it follows the deployment unless set), so it pays no extra call. The season report line (`orwell_accuracy_report`) gives the rate per extractor; the card's gate is under 1%, each reviewed.
"""
from __future__ import annotations

import contextlib
import contextvars
import logging
import os
from typing import Any, Iterator, Optional

logger = logging.getLogger("orwell.shadow_extract")

_ACTIVE: contextvars.ContextVar[bool] = contextvars.ContextVar("orw_shadow_extract", default=False)

#: the engine writes a shadowed extractor would make -> the name that extractor counts under; a name in the reading's own kinds (if any) says what the reading would have proposed for it
WRITES = {
    "confide": ("auto-confide", "confide"),
    "exposeSecret": ("auto-expose-secret", "expose"),
    "tradeSecret": ("auto-trade-secret", "trade"),
    "joinAlliance": ("auto-alliance", None),
    "formAlliance": ("auto-alliance", None),
}
#: what the read-only question may name for the removed extractors -> its counted name, and the reading kind that covers it
REMOVED = {
    "move": ("auto-move-player", "move"),
    "talk-alone": ("auto-talk-alone", "talk-alone"),
    "promise": ("auto-record-promise", "promise"),
    "deal": ("auto-record-deal", "pitch"),
    "offer-answer": ("auto-answer-deal-offer", "offer-answer"),
}
_TRUE = ("1", "true", "yes", "on")


def enabled() -> bool:
    """The dev/measurement setting: an explicit ``game_shadow_extractors`` (or ``ORWELL_SHADOW_EXTRACTORS``) wins; unset, ON when the deployment is not production (``ORWELL_DEPLOYMENT``),
    so the dev practice season needs no settings change and production pays no extra call. Fail-closed: any trouble means off.
    ships-off: ORW-1299 production stays off; the next L3 season reads the miss rates."""
    env = (os.environ.get("ORWELL_SHADOW_EXTRACTORS") or "").strip().lower()
    if env:
        return env in _TRUE
    try:
        from src import settings as _s
        v = _s.get_setting("game_shadow_extractors", None)
        if isinstance(v, bool):
            return v
        from src.orwell_image_spend import is_prod
        return not is_prod()
    except Exception:  # failsoft-ok: the measurement stays off
        return False


@contextlib.contextmanager
def scope(on: bool = True) -> Iterator[None]:
    """Inside this block every engine write named in `WRITES` is counted and not sent."""
    tok = _ACTIVE.set(bool(on))
    try:
        yield
    finally:
        _ACTIVE.reset(tok)


def active() -> bool:
    return _ACTIVE.get()


class _Kinds(dict):
    """kind -> the roster ids the reading aimed that kind at (an empty set: no target named). `in` asks only whether the kind was proposed."""


def _reading_kinds(owner) -> Optional[_Kinds]:
    """The kinds this turn's reading proposed (each with its target ids), or None when the turn was not really read (then nothing is a miss: the reading did not run).
    A private move or call-over also counts as ``talk-alone``, the way the reading represents a private talk."""
    try:
        from src import reading_turn as _rt
        if not _rt.turn_was_read(owner):
            return None
        res = _rt.take(owner) or {}
        kinds = _Kinds()

        def add(kind: str, p: dict) -> None:
            t = p.get("targets") if isinstance(p.get("targets"), dict) else {}
            kinds.setdefault(kind, set()).update(x for x in (t.get("ids") or []) if isinstance(x, str))

        for p in res.get("proposals") or []:
            if not isinstance(p, dict):
                continue
            add(str(p.get("kind")), p)
            if p.get("offerAnswer"):
                add("offer-answer", p)
            if p.get("private") and p.get("kind") in ("move", "call-over", "talk"):
                add("talk-alone", p)
        return kinds
    except Exception:  # failsoft-ok: no reading known, so no miss is counted
        return None


def note(owner, name: str, covered_by: Optional[str] = None, who: Optional[str] = None) -> bool:
    """Count one would-be commit of extractor `name`. A miss only when the reading really read the turn and did not propose the kind that covers it; otherwise it goes in
    ``shadow-unread:`` (the reading did not run) or ``shadow-covered:`` (the reading proposed it too). Returns True for a miss."""
    from src import orwell_sync_ledger as _led
    kinds = _reading_kinds(owner)
    if kinds is None:
        _led.note_counter(owner, "shadow-unread:" + name)
        return False
    if covered_by and covered_by in kinds and not (who and kinds[covered_by] and who not in kinds[covered_by]):   # the same act aimed at a different houseguest is not covered
        _led.note_counter(owner, "shadow-covered:" + name)
        return False
    _led.note_counter(owner, "shadow-would:" + name)
    logger.info("[shadow-extract] %s would have committed what the reading did not", name)
    return True


def note_turn(owner) -> None:
    """One shadowed turn that the reading really read: the denominator of every extractor's rate."""
    if _reading_kinds(owner) is not None:
        from src import orwell_sync_ledger as _led
        _led.note_counter(owner, "shadow-turns")


def note_failed(owner) -> None:
    """The shadow question did not complete (timeout, bad reply): counted on its own and left out of the denominator, so a broken route never reads as 'no misses'."""
    from src import orwell_sync_ledger as _led
    _led.note_counter(owner, "shadow-failed")


def intercept(name: str, args: Any, user: Any) -> Optional[dict]:
    """Called first by ``orwell_engine._call``: inside a shadow scope a write in `WRITES` is counted and answered with a stub, never sent."""
    if not _ACTIVE.get() or name not in WRITES:
        return None
    counted, covered = WRITES[name]
    note(user, counted, covered)
    return {"shadow": True, "applied": False}


def note_claim_commit(owner, tool: str) -> None:
    """A claim-commit the redo would have made (the plan is dropped in shadow); it counts under ``claim-commit:<tool>``."""
    note(owner, "claim-commit:" + str(tool)[:40])


_PROMPT = (
    "You read one turn of a Big Brother game. Say which closed game facts the PLAYER's message and the story that followed implied, from this list only: "
    "move (the player walked to another room), talk-alone (the player and one houseguest went off to talk privately), promise (the player pledged something), "
    "deal (the player pitched or struck a deal), offer-answer (the player answered a deal a houseguest had just put to them). Reply with ONLY a JSON object: "
    '{"commits":[{"kind":"<one of those>","who":"<the roster id, or null>"}]}. An empty list when none. Never invent: name a kind only when the player\'s own words did it.')


async def read_turn(owner, last_user: str, narration: str, house: list, call) -> list:  # noqa: C901
    """The read-only question for the removed extractors; `call` is the loop's own belt model call. Counts a miss for each kind the reading did not propose. Never raises."""
    try:
        if _reading_kinds(owner) is None or not last_user:
            return []
        roster = "\n".join(f'{h.get("id")} = {h.get("name")}' for h in house if h.get("id") and h.get("name"))
        raw = await call(messages=[{"role": "system", "content": _PROMPT},
                                   {"role": "user", "content": f"ROSTER (id = name):\n{roster}\n\nTHE PLAYER'S MESSAGE:\n{last_user[:800]}\n\nWHAT HAPPENED:\n{(narration or '')[:1500]}\n\nJSON:"}]) or ""
        import json
        i, j = raw.rfind('{"commits"'), raw.rfind("}")
        if not (i >= 0 and j > i):
            note_failed(owner)
            return []
        data = json.loads(raw[i:j + 1])
        note_turn(owner)   # the sample completed: only now does the turn count in every rate's denominator
        out = []
        for c in data.get("commits") or []:
            kind = c.get("kind") if isinstance(c, dict) else None
            if kind in REMOVED:
                counted, covered = REMOVED[kind]
                who = c.get("who") if isinstance(c.get("who"), str) else None
                if note(owner, counted, covered, who):
                    out.append(kind)
        return out
    except Exception as exc:  # failsoft-ok: a measurement never touches the turn
        logger.debug("[shadow-extract] read_turn skipped: %s", exc)
        with contextlib.suppress(Exception):
            note_failed(owner)
        return []

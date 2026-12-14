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
    "joinAlliance": ("auto-alliance", "alliance"),
    "formAlliance": ("auto-alliance", "alliance"),
}
#: what the read-only question may name for the removed extractors -> its counted name, and the reading kind that covers it
REMOVED = {
    "move": ("auto-move-player", "move"),
    "talk-alone": ("auto-talk-alone", "private-move"),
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


def _target_ids(args: Any) -> set:
    """The houseguest ids a shadowed write names (a closed handful of argument keys); empty when it names none."""
    out: set = set()
    if isinstance(args, dict):
        for k in ("npc_id", "npcId", "to_npc_id", "toNpcId", "subject", "who", "with", "withId", "inviter"):
            v = args.get(k)
            if isinstance(v, str) and v:
                out.add(v)
        for k in ("members", "ids"):
            if isinstance(args.get(k), list):
                out.update(x for x in args[k] if isinstance(x, str))
    return out


def _reading_kinds(owner) -> Optional[set]:
    """The kinds this turn's reading proposed, or None when the turn was not really read (then nothing is a miss: the reading did not run)."""
    try:
        from src import reading_turn as _rt
        if not _rt.turn_was_read(owner):
            return None
        res = _rt.take(owner)
        if not isinstance(res, dict):  # a reading that was evicted or cleared is no reading: not an empty one that would count every commit as missed
            return None
        kinds = {str(p.get("kind")) for p in res.get("proposals") or [] if isinstance(p, dict)}
        for p in res.get("proposals") or []:  # ORW-1299: a private talk is a move or call-over with `private`, and an alliance is a pitch of that social kind: distinct from plain talk and plain pitch
            if isinstance(p, dict):
                if p.get("kind") in ("move", "call-over") and p.get("private"):
                    kinds.add("private-move")
                if p.get("kind") == "pitch" and p.get("socialKind") in ("form-alliance", "join-alliance"):
                    kinds.add("alliance")
        if any(isinstance(p, dict) and p.get("offerAnswer") for p in res.get("proposals") or []):
            kinds.add("offer-answer")
        return kinds
    except Exception:  # failsoft-ok: no reading known, so no miss is counted
        return None


def _covered(owner, covered_by: str, who: set) -> bool:
    """True when a reading proposal of the covering kind also names the same houseguest (or the write or the proposal names none): the same kind aimed at someone else covers nothing."""
    try:
        from src import reading_turn as _rt
        for p in (_rt.take(owner) or {}).get("proposals") or []:
            if not isinstance(p, dict):
                continue
            ks = {str(p.get("kind"))}
            if p.get("kind") in ("move", "call-over") and p.get("private"):
                ks.add("private-move")
            if p.get("kind") == "pitch" and p.get("socialKind") in ("form-alliance", "join-alliance"):
                ks.add("alliance")
            if p.get("offerAnswer"):
                ks.add("offer-answer")
            if covered_by not in ks:
                continue
            ids = {i for i in ((p.get("targets") or {}).get("ids") or []) if isinstance(i, str)} if isinstance(p.get("targets"), dict) else set()
            if not who or not ids or who & ids:
                return True
        return False
    except Exception:  # failsoft-ok: no reading known; the kind alone decides, as before
        return True


def note(owner, name: str, covered_by: Optional[str] = None, who: Optional[set] = None) -> bool:
    """Count one would-be commit of extractor `name`. A miss only when the reading really read the turn and did not propose the kind that covers it; otherwise it goes in
    ``shadow-unread:`` (the reading did not run) or ``shadow-covered:`` (the reading proposed it too). Returns True for a miss."""
    from src import orwell_sync_ledger as _led
    kinds = _reading_kinds(owner)
    if kinds is None:
        _led.note_counter(owner, "shadow-unread:" + name)
        return False
    if covered_by and covered_by in kinds and _covered(owner, covered_by, who or set()):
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


def intercept(name: str, args: Any, user: Any) -> Optional[dict]:
    """Called first by ``orwell_engine._call``: inside a shadow scope a write in `WRITES` is counted and answered with a stub, never sent."""
    if not _ACTIVE.get() or name not in WRITES:
        return None
    counted, covered = WRITES[name]
    note(user, counted, covered, _target_ids(args))
    return {"shadow": True, "applied": False}


def note_claim_commit(owner, tool: str) -> None:
    """A claim-commit the redo would have made (the plan is dropped in shadow); it counts under ``claim-commit:<tool>``."""
    note(owner, "claim-commit:" + str(tool)[:40])


_PROMPT = (
    "You read one turn of a Big Brother game. Say which closed game facts the PLAYER's message and the story that followed implied, from this list only: "
    "move (the player walked to another room), talk-alone (the player and one houseguest went off to talk privately), promise (the player pledged something), "
    "deal (the player pitched or struck a deal), offer-answer (the player answered a deal a houseguest had just put to them). Reply with ONLY a JSON object: "
    '{"commits":[{"kind":"<one of those>","who":"<the roster id, or null>"}]}. An empty list when none. Never invent: name a kind only when the player\'s own words did it.')


async def read_turn(owner, last_user: str, narration: str, house: list, call) -> list:
    """The read-only question for the removed extractors; `call` is the loop's own belt model call. Counts a miss for each kind the reading did not propose. Never raises."""
    try:
        if _reading_kinds(owner) is None or not last_user:
            return []
        roster = "\n".join(f'{h.get("id")} = {h.get("name")}' for h in house if h.get("id") and h.get("name"))
        raw = await call(messages=[{"role": "system", "content": _PROMPT},
                                   {"role": "user", "content": f"ROSTER (id = name):\n{roster}\n\nTHE PLAYER'S MESSAGE:\n{last_user[:800]}\n\nWHAT HAPPENED:\n{(narration or '')[:1500]}\n\nJSON:"}]) or ""
        import json
        i, j = raw.find("{"), raw.rfind("}")  # any spacing after the brace is valid JSON
        data = json.loads(raw[i:j + 1]) if i >= 0 and j > i else None
        if not isinstance(data, dict) or not isinstance(data.get("commits"), list):
            raise ValueError("no commits list in the reply")  # `{}` or `{"commits": null}` answered nothing: a failed read, not a clean turn
        out = []
        for c in data.get("commits") or []:
            kind = c.get("kind") if isinstance(c, dict) else None
            if kind in REMOVED:
                counted, covered = REMOVED[kind]
                if note(owner, counted, covered, {c["who"]} if isinstance(c.get("who"), str) and c.get("who") else None):
                    out.append(kind)
        return out
    except Exception as exc:  # failsoft-ok: a measurement never touches the turn
        logger.debug("[shadow-extract] read_turn skipped: %s", exc)
        try:  # the turn was counted but the question did not answer: it leaves the denominator, so a dead shadow model cannot lower the rate
            from src import orwell_sync_ledger as _led
            _led.note_counter(owner, "shadow-read-failed")
        except Exception:  # failsoft-ok: telemetry only
            pass
        return []

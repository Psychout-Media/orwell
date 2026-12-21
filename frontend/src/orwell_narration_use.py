"""ORW-510 - the front-end half of the live narration-use record (the live counterpart of season memory).

After a narrated turn the VISIBLE narration is handed back to the engine with ``recordNarrationUse({text})``. The engine reads it with plain
string work (no model call), checks it against a short bounded rolling record of what the narration already used (sentence openings, scene
closers, each houseguest's gestures and lines), counts the repeats and folds it in; the next Show Brief lists the record as "ALREADY USED".
This module only relays the text and logs the engine's counts-only season line, so repetition is visible in the logs every turn.

Hard rules: best-effort and fail-soft (a refused or failed write changes nothing for the player); sends exactly ``{text}``; never touches
hidden state; adds no model call and waits on nothing (it runs alongside the other after-turn records). Gated by the Show Brief flag (the
brief is where the record shows); the engine's ``ORWELL_NARRATION_USAGE=0`` makes the write a no-op.
"""
from __future__ import annotations

import logging
import re
from typing import Awaitable, Callable, Optional

logger = logging.getLogger(__name__)

MAX_TEXT_CHARS = 6000  # the engine's own cut; we never send more
_MIN_CHARS = 40  # a one-liner has no frame worth recording

WriteFn = Callable[[str], Awaitable[dict]]


async def capture(narration: str, write: WriteFn) -> Optional[str]:
    """Relay one turn's visible narration; return the engine's season line when it recorded the turn, else None."""
    text = (narration or "").strip()
    if len(text) < _MIN_CHARS:
        return None
    res = await write(text[:MAX_TEXT_CHARS])
    if not isinstance(res, dict) or not res.get("recorded"):
        return None
    line = res.get("seasonLine")
    if isinstance(line, str) and line:
        logger.info(line)
        return line
    return None


# ORW-735: the mood causes this turn's facts carried (``getMomentPrompt`` -> ``moodCauseRefs``: id, public name, opaque reference), kept per owner until the turn's record step. A turn
# whose facts carried none clears any earlier one, so a stale reference never rides onto a later turn. Nothing here is hidden state: the engine's own opaque references and display names.
_REFS: dict = {}
_REFS_MAX = 256  # an errored turn leaves an entry nobody consumes; the oldest go first (far more than turns in flight at once, so a live turn's entry is never the one pushed out)
_QUOTE_RE = re.compile(r"\"[^\"\n]{2,}\"|\u201c[^\u201d\n]{2,}\u201d")
_REF_RE = re.compile(r"^[a-z0-9]{1,24}$")


def _turn_key(owner, session_id, client_msg_id):
    """The one turn the references belong to: the user, the session and the turn's client message id. None when the turn has no message id (nothing is stashed or counted)."""
    if not isinstance(client_msg_id, str) or not client_msg_id:
        return None
    return (owner or "default", session_id or "", client_msg_id)


def stash_refs(owner, mp, session_id=None, client_msg_id=None) -> None:
    """Keep the cause references of THIS turn's moment prompt (``mp``) under the turn's key, or clear that key when the turn's facts carried none (or ``mp`` is None: the framing failed).
    A regenerated turn frames again under the same key, so its fresh references replace (or clear) the old ones."""
    key = _turn_key(owner, session_id, client_msg_id)
    if key is None:
        return
    items = mp.get("moodCauseRefs") if isinstance(mp, dict) else None
    good = [i for i in (items if isinstance(items, list) else [])
            if isinstance(i, dict) and isinstance(i.get("id"), str) and isinstance(i.get("name"), str) and isinstance(i.get("ref"), str) and _REF_RE.match(i["ref"])]
    _REFS.pop(key, None)
    if good:
        _REFS[key] = good
        while len(_REFS) > _REFS_MAX:
            _REFS.pop(next(iter(_REFS)))


def spoken_ids(narration: str, items: list) -> list:
    """The ids (among ``items``) of the houseguests with a SPOKEN LINE in the shown reply: a paragraph that opens as that houseguest's speaker turn (the same head parser the cast speaker guard
    uses: ``@[Name] - ...`` or ``First Last - "..."``) and carries a quoted line. A name only mentioned in narration, or inside someone else's line, does not count."""
    try:
        from src import cast_speaker_guard as _csg
        out: list = []
        for para in (narration or "").split("\n"):
            head = _csg.head_name(para)
            if not head or not _QUOTE_RE.search(para):
                continue
            for i in items:
                if i["id"] not in out and _csg.is_known(head, [i["name"]]) and not _csg._PRODUCTION_WORDS & _csg._tokens(head):
                    out.append(i["id"])
        return out
    except Exception as e:  # failsoft-ok: no reading means nothing is counted
        logger.debug(f"[narration-repetition] spoken-line read skipped: {e}")
        return []


async def after_turn(narration: str, owner, session_id=None, client_msg_id=None) -> Optional[str]:
    """The live hook (called from the agent loop's end-of-turn banking). Off when the Show Brief is off."""
    key = _turn_key(owner, session_id, client_msg_id)
    items = (_REFS.pop(key, None) if key is not None else None) or []  # ORW-735: one-shot, and only by the record step of the SAME turn (a missing or different key finds nothing)
    try:
        from src.orwell_show_brief import show_brief_enabled
        if not show_brief_enabled():
            return None
        from src import orwell_engine as _oe
        extra: dict = {}
        if items:
            extra = {"mood_causes": {i["id"]: i["ref"] for i in items}, "spoke": spoken_ids(narration, items)}

        async def _write(text: str) -> dict:
            return await _oe.record_narration_use(text, user=owner, **extra)

        return await capture(narration, _write)
    except Exception as e:
        logger.debug(f"[narration-repetition] hook skipped: {e}")
        try:
            from src import log_rings
            log_rings.record_soft_failure("narration-use:hook-failed", e, corrected="the show goes on without it", user=owner)
        except Exception:  # failsoft-ok: recorder-self
            pass
        return None

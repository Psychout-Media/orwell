"""ORW-1289 (TC-3.1, slice 2): where the reading call runs in a turn. Under ``ORWELL_WORLD_FIRST`` only: once per player message, after the engine's own pre-narrator slots and before the narrator's prompt is built,
ONE reading call (`reading_call.read`) is made on the narrator's own model and its proposals are kept for the turn (`take`). Nothing consumes them yet and nothing is committed from them: the old paths (act-first,
plan-commit, the regex gates) still decide the turn, and stay until the whole of step 3 is proven (TC-3.10 to TC-3.12). One call per message: a retry or a second window re-driving the same client message id
reuses the stored reading. Never raises; a call that cannot be made (no route that honours a forced tool choice, a failure) leaves the turn exactly as it was, with the fallback talk proposal and a count.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Optional

logger = logging.getLogger("orwell.reading_turn")

_LOCK = threading.Lock()
_STASH: dict = {}   # user -> {"msg": client message id, "result": reading_call.read result, "at": monotonic}
_MAX_USERS = 256
_READ_THIS_TURN: set = set()  # ORW-1553: owners whose CURRENT turn's message was really read (outcome "read")
_FELL_BACK_THIS_TURN: set = set()  # ORW-1578: owners whose CURRENT turn's reading was made and failed


_GEN: dict = {}  # ORW-1629: user -> the generation of that owner's CURRENT turn (each start_turn opens the next one)


def start_turn(user) -> int:
    """A new turn: nothing has been read for it yet (a card open or a vote beat makes no reading at all). Returns this turn's token."""
    key = user or "default"
    with _LOCK:
        _GEN[key] = _GEN.get(key, 0) + 1
        token = _GEN[key]
    _READ_THIS_TURN.discard(key)
    _FELL_BACK_THIS_TURN.discard(key)
    return token


def current_token(user) -> int:
    return _GEN.get(user or "default", 0)


def end_turn(user, token: Optional[int] = None) -> None:
    """ORW-1629: the turn is over, however it ended. With its `token`, only that turn's mark is cleared: a newer turn for the same owner (a send during a stream, a mid-generation join) has
    opened since, and its mark (the reading already applied its acts) must stand, or its prose would get the tools back and apply them a second time."""
    key = user or "default"
    with _LOCK:
        if token is not None and _GEN.get(key, 0) != token:
            return
    _READ_THIS_TURN.discard(key)
    _FELL_BACK_THIS_TURN.discard(key)


def turn_reading_failed(user) -> bool:
    """ORW-1578: a reading was made for this turn and did not come back; then nothing may be refused to the storyteller on the strength of "nobody read an act"."""
    return (user or "default") in _FELL_BACK_THIS_TURN


def turn_was_read(user) -> bool:
    """ORW-1553: did this turn's reading run? Only then does the storyteller go without the tools the reading owns; on a fallback or with no reading it keeps them, or the act is told and never done."""
    return (user or "default") in _READ_THIS_TURN


def _mark(user, result) -> None:
    if isinstance(result, dict) and result.get("outcome") == "read":
        _READ_THIS_TURN.add(user or "default")
        _FELL_BACK_THIS_TURN.discard(user or "default")
    else:
        _READ_THIS_TURN.discard(user or "default")
        if isinstance(result, dict) and str(result.get("outcome") or "").startswith("fallback"):
            _FELL_BACK_THIS_TURN.add(user or "default")


def put(user, msg_id, result: dict) -> None:
    with _LOCK:
        if len(_STASH) >= _MAX_USERS and (user or "default") not in _STASH:
            _STASH.pop(min(_STASH, key=lambda k: _STASH[k]["at"]), None)
        _STASH[user or "default"] = {"msg": msg_id, "result": result, "at": time.monotonic()}
        _mark(user, result)


def take(user, msg_id=None) -> Optional[dict]:
    """The reading made for this player message (the latest one when no id is given), or None. Not consumed: the later slices read it more than once."""
    with _LOCK:
        e = _STASH.get(user or "default")
    if not e or (msg_id is not None and e["msg"] != msg_id):
        return None
    return e["result"]


def clear(user=None) -> None:
    with _LOCK:
        if user is None:
            _READ_THIS_TURN.clear()
            _STASH.clear()
        else:
            _STASH.pop(user or "default", None)


def deal_pitch_of(res: Optional[dict]) -> Optional[bool]:
    """Did the reading find a pitch? True/False only for a real reading (`outcome == "read"`); None for no reading or a fallback, so the engine keeps today's behaviour."""
    if not isinstance(res, dict) or res.get("outcome") != "read":
        return None
    return any(isinstance(p, dict) and p.get("kind") == "pitch" for p in (res.get("proposals") or []))


def model_call(sess: Any, user: Optional[str]) -> Optional[tuple]:
    """(call, kwargs) for one forced tool call on the session's own narrator model, or None when its route does not honour a forced tool choice."""
    from src.agent_loop import _model_honors_forced_tool_choice
    url = getattr(sess, "endpoint_url", "") or ""
    model = getattr(sess, "model", "") or ""
    if not _model_honors_forced_tool_choice(model, route=url, site="reading"):
        return None
    from src.llm_core import llm_tool_call_async
    from src.endpoint_resolver import resolve_session_headers
    return llm_tool_call_async, {"url": url, "model": model, "headers": resolve_session_headers(sess, user)}


async def _check_nameless_search(text: str, res: dict, *, call, roster: dict, user, kw: dict) -> dict:
    """ORW-1300: a search that names nobody (the player on their own, looking for company) is the one read the corpus shows going wrong without a name or a record to check. It is asked a second time, and only then; no other turn pays a second call. A failed check confirms nothing, so the search is plain talk."""
    from src import reading_call as rc, reading_confirm as cf
    if not any(p.get("kind") == "search" and not (p.get("targets") or {}).get("ids") for p in res.get("proposals") or []):
        return res
    t0 = time.monotonic()
    c = await cf.confirm(text, res["proposals"], call=call, roster=roster, changing=cf.NARROW_KINDS, timeout_s=8.0, **kw)
    rc._count(user, "reading-search-checks")
    if c.get("failed"):
        rc._count(user, "reading-search-check-failed")
    return {**res, "proposals": c["proposals"], "latencyMs": res.get("latencyMs", 0.0) + (time.monotonic() - t0) * 1000.0}


def recent_player_lines(sess: Any, text: Any, n: int = 3) -> list:
    """ORW-1248 (R2-5): the player's last few earlier messages this season, oldest first, as reading history. A pitch built over several messages and closed with "so we are agreed?" names no one in its last
    message; the reading needs the earlier ones. The current message is left out (it is the message). Fail-soft: nothing on any error."""
    try:
        from routes.chat_helpers import _current_season_rows
        rows = _current_season_rows(getattr(sess, "history", None))
        mine = [m.content for m in rows if getattr(m, "role", None) == "user" and isinstance(m.content, str) and m.content.strip()]
        if mine and isinstance(text, str) and mine[-1].strip() == text.strip():
            mine = mine[:-1]  # the message itself, already saved to the history
        return [{"role": "user", "content": c} for c in mine[-n:]]
    except Exception:  # failsoft-ok: the reading is made without them
        return []


async def read_before_narrator(text: Any, user: Optional[str], client_msg_id: Optional[str] = None, *, sess: Any = None, previous_reply: Optional[str] = None,
                               call: Any = None, engine: Any = None) -> Optional[dict]:
    """Make (or reuse) this message's reading. Returns the `reading_call.read` result, or None when nothing was read (flag off, no game started, a card decision open, nothing to read)."""
    try:
        from src import reading_call as rc
        if not rc.enabled() or not isinstance(text, str) or not text.strip():
            return None
        key = user or "default"
        if client_msg_id:
            have = take(user, client_msg_id)
            if have is not None:
                _mark(user, have)
                return have  # a retry or a second window of the same message: one reading per message
        if engine is None:
            from src import orwell_engine as engine  # type: ignore[no-redef]
        state = await engine.get_game_state(user=user)
        if not isinstance(state, dict) or state.get("started") is False:
            return None
        status = await engine.game_status(user=user)
        pend = ((status or {}).get("pending") or {}) if isinstance(status, dict) else {}
        if isinstance(pend, dict) and (pend.get("kind") or "").strip():
            return None  # a card decision is open: the card owns the turn
        wa = await engine.whereabouts(user=user)
        here = (wa or {}).get("room") if isinstance(wa, dict) else None
        roster = {str(h.get("id")): str(h.get("name")) for h in (state.get("house") or []) if isinstance(h, dict) and h.get("id") and h.get("name") and str(h.get("status") or "active") in ("active", "jury")}  # ORW-1248: a juror is named too (askJuror asks one); the engine decides what any act toward them can do
        from src.agent_loop import _EXTRACTION_UNTRUSTED_FENCE, _HOUSE_ROOMS
        kw: dict = {}
        if call is None:
            got = model_call(sess, user)
            if got is None:
                res = {"proposals": rc.fallback(text), "outcome": "fallback:unsupported", "latencyMs": 0.0}
                rc._count(user, "reading-fallback")
                put(user, client_msg_id, res)
                return res
            call, kw = got
        history = recent_player_lines(sess, text) + ([{"role": "assistant", "content": previous_reply}] if previous_reply else [])  # ORW-1248: a pitch made over several messages is read with them, not only the last reply
        from routes.chat_helpers import room_names_of
        res = await rc.read(text, call=call, roster=roster, rooms=list(_HOUSE_ROOMS), history=history, here=str(here or ""), fence=_EXTRACTION_UNTRUSTED_FENCE, user=user,
                            room_names=room_names_of(wa), own_bed_room=str((wa or {}).get("playerBedRoom") or "") if isinstance(wa, dict) else "", **kw)  # ORW-1347: what a person in the house would know
        if res.get("outcome") == "read":
            res = await _check_nameless_search(text, res, call=call, roster=roster, user=user, kw=kw)  # ORW-1300
        logger.info("[reading] outcome=%s kinds=%s ms=%.0f user=%s", res["outcome"], [p["kind"] for p in res["proposals"]], res["latencyMs"], user)  # no content
        put(user, client_msg_id, res)
        return res
    except Exception as exc:  # failsoft-ok: the reading is not yet consumed by anything; the turn runs as it always did
        logger.warning("[reading] skipped (fail-soft): %s", type(exc).__name__)
        return None

"""ORW-1300 (reading slices): what the reading call said this message does about three intents - an invitation along, a call-over, a wait - kept for the turn so the old word gates stand down.

A verdict exists only for a message the reading call really read (``ORWELL_WORLD_FIRST`` AND ``ORWELL_READING_CALL``, outcome "read"). With no verdict (reading off, failed, a card open) every old gate runs
exactly as before. With one, the reading's structured fields are the only source: no pattern over the player's words is consulted for these three intents. The engine still decides every outcome.
"""
from __future__ import annotations

from typing import Any, Optional

#: The app's own headless resume line (static/js/chatMessageActions.js `continueFrom`): not a player's message, so it never passes time.
UI_RESUME_LINE = "Continue from where you left off."

_VERDICT: dict = {}  # owner -> this message's verdict
_MAX_OWNERS = 256


def _key(user) -> str:
    return user or "default"


def _msg(text: Any) -> str:
    return " ".join(str(text or "").split())[:400]


def clear(user=None) -> None:
    """A new turn: last message's verdict is over."""
    _VERDICT.pop(_key(user), None)


def _ids(p: dict, roster: dict) -> list:
    t = p.get("targets") if isinstance(p.get("targets"), dict) else {}
    return [i for i in (t.get("ids") or []) if isinstance(i, str) and i in roster]


def _room(p: dict) -> Optional[str]:
    t = p.get("targets") if isinstance(p.get("targets"), dict) else {}
    return t.get("room") if isinstance(t.get("room"), str) and t.get("room") else None


def split_invites(proposals: Any, *, roster: dict, here: Optional[str]) -> dict:
    """Sort the reading's call-overs: {"invites": [(id, room)], "called": [ids]}. A call-over that says ANOTHER room (its own, or the player's own plain move in the same message) invites them along there;
    one that says no other place calls them to where the player is."""
    props = [p for p in (proposals if isinstance(proposals, list) else []) if isinstance(p, dict)]
    walks = list(dict.fromkeys(r for p in props if p.get("kind") == "move" and not _ids(p, roster) for r in [_room(p)] if r and r != here))
    invites: list = []
    called: list = []
    for p in props:
        if p.get("kind") != "call-over" or (p.get("targets") or {}).get("roomOptions"):  # ORW-1347: to a room not yet settled: nobody is walked anywhere
            continue
        own = _room(p)
        dest = own if own and own != here else (walks[0] if len(walks) == 1 else None)
        for i in _ids(p, roster):
            if dest:
                invites.append((i, dest))
            elif i not in called:
                called.append(i)
    return {"invites": list(dict.fromkeys(invites)), "called": called}


def put(user, text: Any, proposals: Any, *, roster: dict, here: Optional[str], retried: bool = False) -> dict:
    """Keep this message's verdict. `retried`: an earlier attempt at this message already changed the game, so no time is passed a second time."""
    props = [p for p in (proposals if isinstance(proposals, list) else []) if isinstance(p, dict)]
    s = split_invites(props, roster=roster, here=here)
    moves = [p for p in props if p.get("kind") == "move" and not (p.get("targets") or {}).get("roomOptions")]
    along = [i for p in moves if _room(p) or p.get("private") for i in _ids(p, roster)]  # ORW-1520: a walk after someone, with no place said, invites nobody
    invited = [i for i, _ in s["invites"]] + along
    if len(_VERDICT) >= _MAX_OWNERS and _key(user) not in _VERDICT:
        _VERDICT.pop(next(iter(_VERDICT)), None)
    v = {
        "msg": _msg(text),
        "called": s["called"],
        "approach": next((i for p in moves if _room(p) in (None, here) for i in _ids(p, roster)), None),  # ORW-1520: who the player walks over to
        "addressed": next((p["addressed"] for p in props if p.get("addressed") in roster), None),  # ORW-1520: who the player turns to and speaks to
        "asked": set(s["called"]) | set(invited),
        "invite_left": bool(invited),  # True until the reading's own escort commit takes it: an invitation it cannot dispose stays with the old paths
        "refused": set(),
        "wait": None if retried else next((p["wait"] for p in props if isinstance(p.get("wait"), dict)), None),
        "advance": (not retried) and bool(props) and all(p.get("kind") == "advance" for p in props) and _msg(text) != UI_RESUME_LINE,
    }
    _VERDICT[_key(user)] = v
    return v


def verdict(user, text: Any = None) -> Optional[dict]:
    """This message's verdict, or None (then the old gates run). With `text`, only for that very message."""
    v = _VERDICT.get(_key(user))
    if v is None or (text is not None and v["msg"] != _msg(text)):
        return None
    return v


def invite_disposed(user) -> None:
    v = _VERDICT.get(_key(user))
    if v is not None:
        v["invite_left"] = False


def refuse(user, hid: str) -> None:
    """The engine did not bring this houseguest (now): no later write may walk them to the player over that answer."""
    v = _VERDICT.get(_key(user))
    if v is not None:
        v["refused"].add(hid)


def asked(user, text: Any) -> Optional[set]:
    """Who the player asked to come (called over or invited along), less anyone the engine said no for; None when the reading does not own the message."""
    v = verdict(user, text)
    return None if v is None else set(v["asked"]) - set(v["refused"])

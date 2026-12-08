"""ORW-1205 - the durable per-season record of the casting warm and the cast photos.

On 2026-12-01 two front-end restarts during one casting interview each threw the prewarmed work away: the warm's
progress lived only in process memory (``orwell_prewarm._STATE``, ``orwell_cast_genesis._COMMITTED``,
``orwell_cast_identity._APPLIED``, ``orwell_house_authoring._DONE``), so the next ``prewarm-cast`` re-ran cast
genesis, identity and authoring for the SAME season. That changed every houseguest's look, and the portrait sweep
then discarded all 15 approved photos as stale and shot them again (twice, about $1.40). This file is the record
that survives a restart.

One JSON file under ``DATA_DIR`` (the ``orwell_recent_seasons.py`` pattern: atomic write, a missing or corrupt file
reads as empty), one record per user::

    {"<user>": {"season": "<seed>",            # the engine season seed (or "epoch:<cast epoch>" with no warm)
                "steps": {"genesis": true, "identity": true, "house": true},
                "zeitgeist": {...},               # the move-in world snapshot captured during the interview
                "pregame": {...},                 # ORW-1212: producer persona, NPC habits, house culture (adopted at start)
                "photos": {"count": 14,           # cast photos generated this season (the image budget)
                           "npcs": {"npc_3": {"look": "<hash>", "shots": 1, "approved": true}}}}}

A record for another season is replaced, never merged: a new season starts clean. Vault-free: step names, counts,
look hashes and the public move-in snapshot only, never cast text. ORW-1212: the pre-game buffers hold the same public
results season start writes to the engine (the producer's voice overlay, each houseguest's habits keyed by a hash of
their public card, the house culture), never a hidden element; the file stays server-side and is never sent to a browser.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Optional

from src.constants import DATA_DIR

LEDGER_PATH = Path(DATA_DIR) / "orwell_warm_ledger.json"

GENESIS = "genesis"
IDENTITY = "identity"
HOUSE = "house"
STEPS = (GENESIS, IDENTITY, HOUSE)

_LOCK = threading.RLock()


def _key(user: Optional[str]) -> str:
    return (str(user) if user else "default").strip() or "default"


def _season(seed) -> Optional[str]:
    return None if seed is None else str(seed)


def _load() -> dict:
    try:
        data = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception:  # failsoft-ok: a corrupt store reads as "nothing recorded" (the old in-memory behaviour)
        return {}


def _save(data: dict) -> None:
    """Temp file + rename (atomic for readers), without the fsync of `core.atomic_io`: this runs on the event loop once
    per photo, and an fsync there cost ~90 ms each. A crash can lose the last write at worst, which only means that
    piece of work is redone, as before this file existed."""
    path = Path(LEDGER_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}.{threading.get_ident()}")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def record(user: Optional[str]) -> dict:
    """A copy of the user's record ({} when none)."""
    with _LOCK:
        rec = _load().get(_key(user))
    return dict(rec) if isinstance(rec, dict) else {}


def season(user: Optional[str]) -> Optional[str]:
    s = record(user).get("season")
    return str(s) if s else None


def _mutate(user: Optional[str], season_id: Optional[str], fn) -> None:
    """Read-modify-write the user's record for ``season_id`` (a record for another season is replaced). Never
    raises: a failed write only means the next restart redoes that piece of work, as before this file existed."""
    if not season_id:
        return
    try:
        with _LOCK:
            data = _load()
            rec = data.get(_key(user))
            if not isinstance(rec, dict) or str(rec.get("season")) != season_id:
                rec = {"season": season_id, "steps": {}}
            fn(rec)
            data[_key(user)] = rec
            _save(data)
    except Exception:  # failsoft-ok: best-effort-persistence (see the docstring)
        pass


def begin_season(user: Optional[str], seed) -> None:
    """The warm saw this season seed: keep the record when it is the same season, start a clean one otherwise."""
    _mutate(user, _season(seed), lambda rec: None)


def step_done(user: Optional[str], seed, step: str) -> bool:
    s = _season(seed)
    if s is None:
        return False
    rec = record(user)
    return str(rec.get("season")) == s and bool((rec.get("steps") or {}).get(step))


def mark_step(user: Optional[str], seed, step: str) -> None:
    def _f(rec):
        rec.setdefault("steps", {})[step] = True
    _mutate(user, _season(seed), _f)


def clear(user: Optional[str]) -> None:
    """A new season / factory reset: forget the user's record."""
    try:
        with _LOCK:
            data = _load()
            if data.pop(_key(user), None) is not None:
                _save(data)
    except Exception:  # failsoft-ok: best-effort (a stale record is replaced by the next season's seed anyway)
        pass


# ── the move-in world snapshot captured during the interview ────────────────────────────────

def put_zeitgeist(user: Optional[str], snapshot: dict) -> None:
    sid = season(user)

    def _f(rec):
        rec["zeitgeist"] = snapshot
    _mutate(user, sid, _f)


def take_zeitgeist(user: Optional[str]) -> Optional[dict]:
    z = record(user).get("zeitgeist")
    return dict(z) if isinstance(z, dict) else None


def drop_zeitgeist(user: Optional[str]) -> None:
    sid = season(user)

    def _f(rec):
        rec.pop("zeitgeist", None)
    _mutate(user, sid, _f)


# ── the per-season cast photo ledger (the hard guard on image spend) ────────────────────────

def photos(user: Optional[str], season_id: str) -> dict:
    rec = record(user)
    if str(rec.get("season")) != season_id:
        return {"count": 0, "npcs": {}}
    p = rec.get("photos")
    return p if isinstance(p, dict) else {"count": 0, "npcs": {}}


def update_photos(user: Optional[str], season_id: str, fn) -> None:
    def _f(rec):
        p = rec.get("photos")
        if not isinstance(p, dict):
            p = {"count": 0, "npcs": {}}
        p.setdefault("npcs", {})
        p.setdefault("count", 0)
        fn(p)
        rec["photos"] = p
    _mutate(user, season_id, _f)


# ── ORW-1212: the pre-game buffers (producer persona, NPC habits, house culture) ────────────
# Computed during the casting interview and adopted at season start (the engine refuses `recordNpcTraits` and
# `recordHouseCulture` without a live house, and the producer must not change voice mid-interview). Shape:
#   "pregame": {"producer": {<overlay>}, "traits": {"npc_3": {"card": "<public card hash>", "traits": {...}}},
#               "culture": {...}}
PREGAME_PRODUCER = "producer"
PREGAME_TRAITS = "traits"
PREGAME_CULTURE = "culture"


def pregame(user: Optional[str]) -> dict:
    """A copy of the user's pre-game buffers ({} when none)."""
    p = record(user).get("pregame")
    return json.loads(json.dumps(p)) if isinstance(p, dict) else {}


def put_pregame(user: Optional[str], key: str, value, *, hid: Optional[str] = None) -> None:
    """Buffer one result for this season: the producer overlay or the house culture (``key``), or one houseguest's
    traits (``key=PREGAME_TRAITS`` with ``hid``). Written at once, so a restart keeps every finished item."""
    sid = season(user)

    def _f(rec):
        p = rec.get("pregame")
        if not isinstance(p, dict):
            p = {}
        if key == PREGAME_TRAITS:
            t = p.get(PREGAME_TRAITS)
            if not isinstance(t, dict):
                t = {}
            t[str(hid)] = value
            p[PREGAME_TRAITS] = t
        else:
            p[key] = value
        rec["pregame"] = p
    _mutate(user, sid, _f)


def drop_pregame(user: Optional[str], key: str) -> None:
    """Forget one buffer once season start has adopted it (never adopted twice)."""
    sid = season(user)

    def _f(rec):
        p = rec.get("pregame")
        if isinstance(p, dict):
            p.pop(key, None)
    _mutate(user, sid, _f)

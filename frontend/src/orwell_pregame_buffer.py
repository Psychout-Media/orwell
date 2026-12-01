"""ORW-1212 - the producer persona, NPC habits and house culture, computed during the casting interview.

Kevin 2026-12-01: everything the move-in needs is generated in the background during the casting interview, so it is
done by the end of it. Three season-start steps still ran only at ``createCharacter`` (ORW-970 checklist):

* the producer-persona deepening (``orwell_producer_authoring``, one model call);
* the NPC habits, one call per houseguest, and the house culture, one call (``orwell_npc_minds_words``).

The engine refuses ``recordNpcTraits`` / ``recordHouseCulture`` without a live house, and deepening the producer while
the player is talking to the casting producer would change that voice mid-interview. So the SAME calls run earlier and
their results are held in a pre-game buffer on the durable warm ledger (``orwell_warm_ledger``, ORW-1205); season start
then ADOPTS them with one engine write each and no model call. A restart keeps every finished item (each houseguest's
habits are written to the ledger as they land), and the resumed warm only makes the calls still missing.

Rules kept: the prompts are the modules' own (nothing re-worded); the producer stays player-independent; each habits call
sees one houseguest's public profile (ADR 0019); a houseguest whose card changed after its habits were buffered (a
name-collision nudge, a coherence repair) is not adopted and season start authors it live, exactly as before. No new
model spend: an item is either buffered or authored at season start, never both (season start waits for a buffer job
still running before it reads the buffer).

``ORWELL_PREGAME_BUFFER=0`` turns the interview-time runs off (season start then authors everything, as before). Tests
inject the model resolver; they never call a live model.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import secrets
from typing import Optional

logger = logging.getLogger(__name__)

# How many habits calls run at once during the interview (the season-start path runs them one at a time; the interview
# has the time, the player is waiting for nothing here, and a small cap keeps the provider unflooded).
HABITS_CONCURRENCY = 3
# Season start waits at most this long for an interview-time job still running before it reads the buffer; past it the
# job is cancelled and season start authors what is missing (so nothing is ever paid for twice).
SETTLE_TIMEOUT_S = 90.0

PERSONA = "persona"
HABITS = "habits"

# user key -> {"persona": status, "habits": status}; status: running | done | failed | off
_STATUS: dict = {}
_TASKS: dict = {}


def enabled() -> bool:
    return (os.environ.get("ORWELL_PREGAME_BUFFER", "1") or "1").strip() not in ("0", "false", "off", "no")


def _key(user: Optional[str]) -> str:
    return user or "default"


def card_key(card: dict) -> str:
    """A stable hash of one houseguest's PUBLIC card minus the name (the habits call's whole input, less the name a
    late collision nudge may change). A changed card means its buffered habits are not adopted."""
    from src.orwell_npc_minds_words import public_card
    pc = {k: v for k, v in public_card(card).items() if k != "name"}
    return hashlib.sha256(json.dumps(pc, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


async def _resolve(user: Optional[str]):
    """The same utility-model resolver the season-start steps use. Tests monkeypatch this."""
    from src.orwell_cast_authoring import _resolve_llm_fn
    return await _resolve_llm_fn(user)


def status(user: Optional[str]) -> dict:
    return dict(_STATUS.get(_key(user)) or {})


def _set(user: Optional[str], step: str, value: str) -> None:
    _STATUS.setdefault(_key(user), {})[step] = value


def reset(user: Optional[str] = None) -> None:
    """A new season or a global reset: forget the in-memory status and cancel running jobs (the ledger record is
    cleared by ``orwell_warm_ledger.clear``)."""
    keys = list(_TASKS) if user is None else [_key(user)]
    for k in keys:
        for t in (_TASKS.pop(k, None) or {}).values():
            if t is not None and not t.done():
                t.cancel()
        _STATUS.pop(k, None)
    if user is None:
        _STATUS.clear()


def _spawn(user: Optional[str], step: str, coro) -> bool:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        coro.close()
        return False
    t = loop.create_task(coro)
    _TASKS.setdefault(_key(user), {})[step] = t
    return True


def _running(user: Optional[str], step: str) -> bool:
    t = (_TASKS.get(_key(user)) or {}).get(step)
    return t is not None and not t.done()


# ── the producer persona ─────────────────────────────────────────────────────────────────────

def start_producer(user: Optional[str]) -> bool:
    """Start the producer-persona deepening now (it needs nothing from the cast or the player). Idempotent: a held
    overlay or a running job is left alone. Returns whether a job was started."""
    from src import orwell_warm_ledger as L
    if not enabled():
        _set(user, PERSONA, "off")
        return False
    if L.pregame(user).get(L.PREGAME_PRODUCER):
        _set(user, PERSONA, "done")
        return False
    if _running(user, PERSONA) or status(user).get(PERSONA) == "failed":
        return False
    _set(user, PERSONA, "running")
    return _spawn(user, PERSONA, _run_producer(user))


async def _run_producer(user: Optional[str]) -> None:
    from src import orwell_producer_authoring as P
    from src import orwell_warm_ledger as L
    try:
        llm_fn = await _resolve(user)
        if llm_fn is None:
            _set(user, PERSONA, "failed")  # no model: season start keeps today's path (the seeded floor stands)
            return

        async def _hold(overlay: dict) -> dict:
            L.put_pregame(user, L.PREGAME_PRODUCER, overlay)
            return {"accepted": True, "held": True}

        res = await P.author_producer(llm_fn, _hold, anchor_seed=secrets.randbits(32))
        ok = isinstance(res, dict) and res.get("held")
        _set(user, PERSONA, "done" if ok else "failed")
        logger.info("[pregame] producer persona %s during the interview for %s", "buffered" if ok else "not buffered", _key(user))
    except asyncio.CancelledError:
        _set(user, PERSONA, "failed")
        raise
    except Exception as e:  # failsoft-ok: season start authors the producer live, as before
        _set(user, PERSONA, "failed")
        logger.info("[pregame] producer persona skipped: %s", e)


# ── NPC habits and house culture ─────────────────────────────────────────────────────────────

def _npc_cards(cast: list) -> list:
    return [c for c in (cast or []) if isinstance(c, dict) and c.get("id") and not c.get("isPlayer") and c.get("id") != "player"]


def habits_counts(user: Optional[str], total: int) -> tuple:
    """(done, total) for the readiness stage: every houseguest's habits plus the one house culture."""
    from src import orwell_warm_ledger as L
    p = L.pregame(user)
    n = len(p.get(L.PREGAME_TRAITS) or {}) + (1 if p.get(L.PREGAME_CULTURE) else 0)
    return min(n, total + 1), total + 1


def _plan_habits(user: Optional[str], cast: list):
    """(cards, todo, need_culture) for the items not already buffered for an unchanged card, or None when nothing is left."""
    from src import orwell_warm_ledger as L
    cards = _npc_cards(cast)
    if not cards:
        return None
    held = L.pregame(user)
    traits = held.get(L.PREGAME_TRAITS) or {}
    todo = [c for c in cards if (traits.get(str(c["id"])) or {}).get("card") != card_key(c)]
    need_culture = not held.get(L.PREGAME_CULTURE)
    if not todo and not need_culture:
        return None
    return cards, todo, need_culture


def start_habits(user: Optional[str], cast: list) -> bool:
    """Start the habits (one call per houseguest) and the house culture (one call) over the authored pre-game cast.
    Only the items not already buffered for an unchanged card are run (a resumed warm finishes the rest). Idempotent
    while a job runs. Returns whether a job was started."""
    return start_habits_after(user, None, cast=cast)


def start_habits_after(user: Optional[str], fetch, *, cast: Optional[list] = None) -> bool:
    """Like ``start_habits``, but the job first awaits ``fetch()`` for the authored cast (the job is registered at once,
    so a season start in between waits for it instead of authoring the same houseguests a second time)."""
    if not enabled():
        _set(user, HABITS, "off")
        return False
    if _running(user, HABITS):
        return False

    async def _job():
        try:
            c = cast if fetch is None else await fetch()
        except asyncio.CancelledError:
            raise
        except Exception as e:  # failsoft-ok: season start does it live, as before
            logger.info("[pregame] authored cast not read: %s", e)
            c = None
        plan = _plan_habits(user, c or [])
        if plan is None:
            _set(user, HABITS, "done" if c else "failed")
            return
        cards, todo, need_culture = plan
        await _run_habits(user, cards, todo, need_culture=need_culture)

    _set(user, HABITS, "running")
    return _spawn(user, HABITS, _job())


async def _run_habits(user: Optional[str], cards: list, todo: list, *, need_culture: bool) -> None:
    from src import orwell_npc_minds_words as W
    from src import orwell_warm_ledger as L
    try:
        llm_fn = await _resolve(user)
        if llm_fn is None:
            _set(user, HABITS, "failed")
            return
        sem = asyncio.Semaphore(HABITS_CONCURRENCY)

        async def _one(card: dict) -> None:
            hid = str(card["id"])
            ck = card_key(card)

            async def _hold(req: dict) -> dict:
                for t in (req or {}).get("traits") or []:
                    if str(t.get("id")) == hid:
                        L.put_pregame(user, L.PREGAME_TRAITS, {"card": ck, "traits": {k: v for k, v in t.items() if k != "id"}}, hid=hid)
                return {"accepted": len((req or {}).get("traits") or []), "rejected": 0}

            async with sem:
                await W.author_traits([card], llm_fn, _hold)  # the season-start call for this one houseguest, earlier

        await asyncio.gather(*[_one(c) for c in todo])
        if need_culture:
            async def _hold_culture(req: dict) -> dict:
                L.put_pregame(user, L.PREGAME_CULTURE, req)
                return {"accepted": True, "held": True}
            await W.author_culture(cards, llm_fn, _hold_culture)
        _set(user, HABITS, "done")
        p = L.pregame(user)
        logger.info("[pregame] habits for %d of %d houseguest(s) and %s house culture buffered during the interview for %s",
                    len(p.get(L.PREGAME_TRAITS) or {}), len(cards), "the" if p.get(L.PREGAME_CULTURE) else "no", _key(user))
    except asyncio.CancelledError:
        _set(user, HABITS, "failed")
        raise
    except Exception as e:  # failsoft-ok: season start authors what is missing, as before
        _set(user, HABITS, "failed")
        logger.info("[pregame] habits and culture skipped: %s", e)


def pending(user: Optional[str], total: int) -> list:
    """The readiness entries still pending: ``[(stage, done, total)]`` for the persona and the habits. A step that is
    off, failed (season start does it live) or finished is not pending."""
    if not enabled():
        return []
    from src import orwell_warm_ledger as L
    out = []
    st = status(user)
    if not L.pregame(user).get(L.PREGAME_PRODUCER) and st.get(PERSONA) not in ("off", "failed", "done"):
        out.append((PERSONA, 0, 1))
    if total:
        done, tot = habits_counts(user, total)
        if done < tot and st.get(HABITS) not in ("off", "failed", "done"):
            out.append((HABITS, done, tot))
    return out


# ── adoption at season start ─────────────────────────────────────────────────────────────────

async def settle(user: Optional[str], step: str, timeout: float = SETTLE_TIMEOUT_S) -> None:
    """Season start: let an interview-time job still running finish (its calls are already paid for), up to
    ``timeout``; past it the job is cancelled and season start authors what is missing."""
    t = (_TASKS.get(_key(user)) or {}).get(step)
    if t is None or t.done():
        return
    try:
        await asyncio.wait_for(asyncio.shield(t), timeout=timeout)
    except asyncio.TimeoutError:
        t.cancel()
    except Exception:  # failsoft-ok: the job's own handler logged it
        pass


async def take_producer(user: Optional[str]) -> Optional[dict]:
    """The buffered producer overlay (after letting a running job finish), or None."""
    from src import orwell_warm_ledger as L
    await settle(user, PERSONA)
    o = L.pregame(user).get(L.PREGAME_PRODUCER)
    return dict(o) if isinstance(o, dict) and o else None


async def take_words(user: Optional[str], house: list) -> dict:
    """Split the live season cast into what the buffer covers and what season start must still author:
    ``{"traits": [{id, ...}], "pending": [cards], "culture": dict|None}``. A houseguest's buffered habits are adopted
    only when its public card is unchanged since they were made."""
    from src import orwell_warm_ledger as L
    await settle(user, HABITS)
    p = L.pregame(user)
    held = p.get(L.PREGAME_TRAITS) or {}
    traits, rest = [], []
    for c in house or []:
        if not isinstance(c, dict) or not c.get("id"):
            continue
        h = held.get(str(c["id"]))
        if isinstance(h, dict) and isinstance(h.get("traits"), dict) and h.get("card") == card_key(c):
            traits.append({"id": c["id"], **h["traits"]})
        else:
            rest.append(c)
    culture = p.get(L.PREGAME_CULTURE)
    return {"traits": traits, "pending": rest, "culture": dict(culture) if isinstance(culture, dict) and culture else None}


def drop(user: Optional[str], *keys: str) -> None:
    from src import orwell_warm_ledger as L
    for k in keys:
        L.drop_pregame(user, k)

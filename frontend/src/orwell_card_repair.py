"""ORW-1490 part 2: a casting fix repairs the public card text of the season already being played.

The rule: **a value the narrator or the player has already been given is never removed.** The card checks
that need no model are run over each dealt houseguest; each finding proposes one or more corrections. A
correction is applied only when nothing it would take off the card has been said about that houseguest in
the chat, the day ledger, the recap or the player's visible record. Otherwise the card is left as it is and
the finding is recorded (rule codes only). The first correction listed is what a new cast would get; a
two-sided fault (two heights) lists both, so the unsaid side is the one that gives way.

What "said" means: text written or recorded. The roster block the narrator prompt is rebuilt from on every
turn, and the House card the player may never have opened, do not count (they would make every value said).

Never touched: name, age, gender, job, hometown, voice, casting type, relationships, secrets, goals, events.
The engine (`recordCardRepair`) enforces the field list and keeps every replaced value in the save.

No model call in these checks. One houseguest per background tick, never during a turn or a cast generation.

Then, once per season and `FIT_VERSION`, the casting director's outfit audit (`fit_audit_pass`, a model call)
is run over a season that never had it under today's rule, with the same bar: a rewrite that would take a said
piece off a card is refused.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import copy
import hashlib
import json
import logging
import re
import time
from pathlib import Path
from typing import Optional

from core.atomic_io import atomic_write_json
from src.constants import DATA_DIR

logger = logging.getLogger(__name__)

CHECK_VERSION = 1  # bump after a casting fix to run the checks over dealt seasons again
FIT_VERSION = 1  # bump after a change to the outfit audit to run it over dealt seasons again
FIT_TRIES = 3
REPORT_DIR = Path(DATA_DIR) / "orwell_card_repair"
_WAITS_S = (300.0, 900.0, 2700.0)  # the ORW-1470 growing wait, then every two hours
_STEADY_S = 7200.0

_STORY_FIELDS = ("biography", "identityConcept")
# The look codes that are contradictions (the others are matters of taste or of photo shape).
_LOOK_CODES = ("gray-hair-young", "build-contradiction", "signature-hair", "signature-not-worn", "pronoun-mismatch",
               "label-leak", "wardrobe-unreal", "wardrobe-not-garment")
_RESHOOT_FIELDS = ("heightBuild", "hair", "style", "wardrobe", "photoHair", "lookSignature", "onCamera")
_HEIGHT_RE = re.compile(r"\b(tall|short|petite|towering|(?:of )?(?:average|medium)[ -]height|mid-height)\b", re.I)
_WORD_RE = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
_FILLER = frozenset("a an and the of in on at to with is are was were be been has have had it its their his her he she they them him "
                    "who that this these those as for from by or but not very".split())
_PRONOUNS = frozenset("he him his himself she her hers herself".split())
_ONES = "one two three four five six seven eight nine".split()
_AGE_WORDS = {18: "eighteen", 19: "nineteen"}
for _i, _t in enumerate("twenty thirty forty fifty sixty seventy eighty".split()):
    _AGE_WORDS[(_i + 2) * 10] = _t
    for _j, _o in enumerate(_ONES):
        _AGE_WORDS[(_i + 2) * 10 + _j + 1] = f"{_t}-{_o}"


# ── the findings ─────────────────────────────────────────────────────────────────

def _tidy(text: str) -> str:
    text = re.sub(r"\s+([,.;])", r"\1", re.sub(r"[ \t]{2,}", " ", text))
    return re.sub(r",(\s*,)+", ",", text).strip(" ,")


def _keep_height(text: str, keep: int) -> str:
    n = -1

    def one(m):
        nonlocal n
        n += 1
        return m.group(0) if n == keep else ""
    return _tidy(_HEIGHT_RE.sub(one, text))


def _story_findings(card: dict, cast: list, field: str, text: str) -> list:
    from src import orwell_cast_authoring as A
    profile = {"physicalCharacteristics": card.get("physicalCharacteristics")}
    out = []

    def add(code, new):
        if new != text and new.strip():
            out.append({"field": field, "rule": code, "candidates": [new]})
        else:
            out.append({"field": field, "rule": code, "candidates": []})
    if A.story_name_codes(text, card, cast):
        add("story-name", A.repair_story_name(text, card, cast))
    bad = A.pronoun_conflict_sentences(text, card)
    if bad:
        parts = A._sentences(text)
        for i in bad:
            parts[i] = A._swap_pronouns(parts[i], str(card.get("genderPresentation") or "").strip().lower())
        add("story-pronoun", "".join(parts))
    spans = A._wrong_age_spans(text, card)
    if spans:
        new = text
        for a, b in sorted(spans, reverse=True):
            new = new[:a] + str(A._age_of(card)) + new[b:]
        add("story-age", new)
    if field == "biography":
        for code in A.story_missing_features(text, profile, card):
            new = A._drop_feature(text, code)
            # the same word naming their own job or town is no look feature (a "tattoo artist" stays one)
            if not removed_terms(text, new, "story-feature") & set(_WORD_RE.findall(f"{card.get('vocation')} {card.get('hometown')}".lower())):
                add("story-feature", new)
    if A._BB_RE.search(text):
        add("story-show-name", A._BB_RE.sub("Orwell", text))
    return out


def findings(card: dict, cast: list) -> list:
    """[{field, rule, candidates}] for one dealt card. A candidate is the new value (None = clear the line);
    no candidate means the fault cannot be mended without inventing or emptying something."""
    from src import orwell_cast_authoring as A
    out = []
    for field in _STORY_FIELDS:
        text = card.get(field)
        if isinstance(text, str) and text.strip():
            out += _story_findings(card, cast, field, text)
    pc = card.get("physicalCharacteristics")
    if not isinstance(pc, dict):
        return out
    hb = str(pc.get("heightBuild") or "")
    words = [m.group(0).lower() for m in _HEIGHT_RE.finditer(hb)]
    two_heights = len({w.replace("-", " ").replace("of ", "") for w in words}) > 1
    if two_heights:
        out.append({"field": "heightBuild", "rule": "build-contradiction",
                    "candidates": [_keep_height(hb, i) for i in range(len(words))]})
    for code in A.look_problems({"physicalCharacteristics": pc}, card):
        if code not in _LOOK_CODES or (code == "build-contradiction" and two_heights):
            continue
        if code == "pronoun-mismatch":
            gender = str(card.get("genderPresentation") or "").strip().lower()
            for f in ("onCamera", "photoHair"):
                if A.pronoun_mismatch(str(pc.get(f) or ""), gender):
                    out.append({"field": f, "rule": code, "candidates": [A._swap_pronouns(str(pc[f]), gender)]})
            continue
        mended = {"physicalCharacteristics": json.loads(json.dumps(pc))}
        A.apply_look_fallbacks(mended, card, [code])
        new = mended["physicalCharacteristics"]
        changed = [f for f in pc if new.get(f) != pc.get(f)]
        if code in ("wardrobe-unreal", "wardrobe-not-garment"):
            # the style line is a manner of dress (the engine's own dealt lines name keys and visors): garments are judged in the wardrobe only
            if "wardrobe" not in changed:
                continue
            changed = ["wardrobe"]
        if not changed:
            out.append({"field": "physicalCharacteristics", "rule": code, "candidates": []})
        for f in changed:
            # a card needs its look lines (an emptied one would send the whole card back to the writer); only the signature may go
            ok = new.get(f) not in (None, "", []) or f == "lookSignature"
            out.append({"field": f, "rule": code, "candidates": [new.get(f)] if ok else []})
    return out


# ── what has been said ───────────────────────────────────────────────────────────

def _text(value) -> str:
    return " ".join(str(x) for x in value) if isinstance(value, list) else str(value or "")


def removed_terms(before, after, rule: str) -> set:
    """The words the correction takes off the card: what must not have been said."""
    old, new = _WORD_RE.findall(_text(before).lower()), _WORD_RE.findall(_text(after).lower())
    gone = set(old) - set(new)
    if rule.endswith("pronoun") or rule == "pronoun-mismatch":
        return gone & _PRONOUNS
    gone -= _FILLER
    for w in list(gone):
        if w.isdigit() and int(w) in _AGE_WORDS:
            gone.add(_AGE_WORDS[int(w)])
    return gone


def was_said(corpus: list, card: dict, cast: list, terms: set, *, pronoun: bool = False) -> bool:
    """True when any of `terms` appears in a record that is, or could be, about this houseguest: one that names
    them, or one that names nobody and speaks of someone in their pronouns. A pronoun is read a sentence at a
    time, and only beside their name alone."""
    if not terms:
        return False

    def first(c):
        parts = str(c.get("name") or "").split()
        return parts[0].lower() if parts else ""
    own = first(card)
    others = {first(c) for c in cast if c.get("id") != card.get("id")} - {own, ""}
    theirs = {"man": {"he", "him", "his"}, "woman": {"she", "her", "hers"}}.get(
        str(card.get("genderPresentation") or "").lower(), {"they", "them", "their"})
    hit = re.compile(r"(?<![\w-])(?:%s)(?![\w-])" % "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True)))
    for record in corpus:
        for piece in (re.split(r"(?<=[.!?])\s+", record) if pronoun else [record]):
            low = piece.lower()
            if not hit.search(low):
                continue
            words = set(_WORD_RE.findall(low.replace("'s", "")))
            if own in words and not (pronoun and words & others):
                return True
            if not pronoun and words & theirs and not (words & (others | {own})):
                return True
    return False


def _strings(value, out: list) -> list:
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, dict):
        for v in value.values():
            _strings(v, out)
    elif isinstance(value, list):
        for v in value:
            _strings(v, out)
    return out


def _transcript(user: Optional[str]) -> list:
    from core.database import ChatMessage, Session, SessionLocal
    db = SessionLocal()
    try:
        q = db.query(ChatMessage.content).join(Session, Session.id == ChatMessage.session_id).filter(
            ChatMessage.role.in_(("user", "assistant")))
        if user:  # another user's chat is never read; unowned rows are the single-user posture's own
            q = q.filter((Session.owner == user) | (Session.owner.is_(None)))
        return [row[0] for row in q.all() if row[0]]
    finally:
        db.close()


async def said_corpus(user: Optional[str]) -> list:
    """Everything written or recorded that the narrator or the player has been given. Raises on any failed read:
    a repair never runs on a partial record."""
    from src import orwell_engine
    out = await asyncio.to_thread(_transcript, user)
    for read in (orwell_engine.day_ledger, orwell_engine.season_recap, orwell_engine.get_visible_state):
        _strings(await read(user=user), out)
    return out


# ── the pass ─────────────────────────────────────────────────────────────────────

def report_path(user: Optional[str]) -> Path:
    from src import orwell_portraits as P
    return REPORT_DIR / f"{P._safe_user(user)}.json"


def load_report(user: Optional[str]) -> dict:
    try:
        data = json.loads(report_path(user).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # failsoft-ok: expected-empty (no report yet; an unreadable one is rebuilt, the engine's repair is idempotent)
        return {}


def _save(user, report: dict) -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    atomic_write_json(str(report_path(user)), report, indent=2)


# ORW-1461: one writer thread, so two saves of the report land in the order they were asked for (first in, first out) and the
# fsync + rename never runs on the event loop. The temp file is named by pid, so two writers at once would also collide.
_SAVE_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="card-repair-save")


async def _save_async(user, report: dict) -> None:
    """`_save` off the event loop: the same bytes to the same file, written atomically, finished before this returns. The report
    is copied first, so the caller's later edits cannot reach a write already under way."""
    snapshot = copy.deepcopy(report)
    await asyncio.get_running_loop().run_in_executor(_SAVE_POOL, _save, user, snapshot)


def _busy(user) -> bool:
    from src import orwell_portraits as P
    return P._generation_running(user) or P._turn_open(user)


def _season(cast: list) -> str:
    key = "|".join(sorted(f"{c.get('id')}:{c.get('name')}" for c in cast))
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


async def repair_one(user: Optional[str], card: dict, cast: list) -> list:
    """Check and mend one houseguest. Returns the report entries (codes only). Raises when it should be retried."""
    from src import orwell_engine
    hid = str(card.get("id"))
    entries: list = []
    repairs: dict = {}
    rules: dict = {}
    found = findings(card, cast)
    corpus = await said_corpus(user) if found else []
    work = dict(card)
    work["physicalCharacteristics"] = dict(card.get("physicalCharacteristics") or {})
    done: set = set()

    def held(f):
        return (work if f["field"] in _STORY_FIELDS else work["physicalCharacteristics"]).get(f["field"])

    def key(f):  # the same fault again: same place, same rule, same words to take off
        gone = removed_terms(held(f), f["candidates"][0], f["rule"]) if f["candidates"] else set()
        return (f["field"], f["rule"], frozenset(gone))
    while found:
        f = found[0]
        field, rule = f["field"], f["rule"]
        done.add(key(f))
        before = held(f)
        pick = next((c for c in f["candidates"] if not was_said(corpus, card, cast, removed_terms(before, c, rule),
                                                                pronoun="pronoun" in rule)), _NONE)
        if pick is _NONE:
            why = "already-said" if f["candidates"] else "cannot-be-mended"
            entries.append({"id": hid, "field": field, "rule": rule, "outcome": "left", "why": why})
        else:
            (work if field in _STORY_FIELDS else work["physicalCharacteristics"])[field] = pick
            repairs[field] = pick
            rules.setdefault(field, []).append(rule)
        found = [x for x in findings(work, cast) if key(x) not in done]  # on the card as it now stands
    if _busy(user):
        raise RuntimeError("a turn started")
    payload = [{"field": f, "rule": "+".join(rules[f]), **({"clear": True} if v is None else {"value": v})} for f, v in repairs.items()]
    res = await orwell_engine.record_card_repair(hid, payload, user=user)
    if not isinstance(res, dict) or not res.get("accepted"):
        reason = res.get("reason") if isinstance(res, dict) else None
        if reason != "returner":
            raise RuntimeError(f"engine refused: {reason}")
        return [{"id": hid, "field": f["field"], "rule": f["rule"], "outcome": "left", "why": "returner"} for f in findings(card, cast)]
    for field, rs in rules.items():
        refused = field in (res.get("refused") or [])
        entries += [{"id": hid, "field": field, "rule": r, "outcome": "left" if refused else "repaired",
                     **({"why": "engine-refused"} if refused else {})} for r in rs]
    for code in res.get("traitCodes") or []:  # voice and casting type are identity: recorded, never rewritten
        if code != "trait-height-build":
            entries.append({"id": hid, "field": "traits", "rule": str(code), "outcome": "left", "why": "identity-never-rewritten"})
    if set(res.get("fields") or []) & set(_RESHOOT_FIELDS):
        try:
            await _reshoot(hid, card, user)  # the look moved: the photo follows, within the season's allowance
        except Exception as e:  # failsoft-ok: best-effort-enrichment (the old photo stays; the card repair itself is done)
            logger.info("[card-repair] re-shoot kick for %s failed: %s", hid, type(e).__name__)
    return entries


_NONE = object()


async def _reshoot(hid: str, card: dict, user) -> None:
    """A face already shown is replaced only once the new one exists. The authoring re-shoot and the staleness sweep
    delete it first, which would leave a blank when the provider refuses (no balance, the season's allowance spent),
    so the face takes today's fingerprint and is re-shot in place."""
    from src import orwell_engine
    from src import orwell_portraits as P
    entry = P.load_manifest(user).get(P._safe_id(hid))
    if not isinstance(entry, dict) or P.portrait_file(user, hid) is None:
        P.kickoff_authored_reshoot(hid, user)  # no face yet: a plain first shot
        return
    if entry.get("source") == "upload" or P.image_gen_disabled():
        return
    from src import orwell_portrait_upgrade as U
    P._rebaseline_fingerprint(user, hid, P._look_fingerprint(await orwell_engine.get_portrait_prompt(hid, user=user)))
    await U.shoot_one(user, hid, card)


async def note_fit_audited(user: Optional[str]) -> None:
    """Casting just ran the outfit audit over this season's cast: the dealt-season step does not ask again."""
    try:
        from src import orwell_cast_authoring as A
        state = await A.full_cast_for(user)
        cast = [h for h in (state or {}).get("house") or [] if isinstance(h, dict) and h.get("id") and h.get("id") != "player"]
        if not cast:
            return
        report, season = load_report(user), _season(cast)
        if report.get("season") != season or report.get("version") != CHECK_VERSION:
            report = {"season": season, "version": CHECK_VERSION, "guests": {}, "entries": []}
        report["fit"] = {"done": True, "version": FIT_VERSION}
        await _save_async(user, report)
    except Exception as e:  # failsoft-ok: best-effort-enrichment (at worst the audit is asked once more)
        logger.info("[card-repair] outfit audit not noted: %s", type(e).__name__)


async def _fit_step(user: Optional[str], cast: list, report: dict, t: float) -> str:
    fit = report.get("fit") if (report.get("fit") or {}).get("version") == FIT_VERSION else {}
    if fit.get("done") or len(cast) < 2:
        return "done"
    if fit.get("nextAt", 0) > t:
        return "waiting"
    from src import orwell_cast_authoring as A
    from src import orwell_engine
    llm_fn = await A.resolve_authoring_llm_fn(user)
    if llm_fn is None:
        return "done"  # no model to ask: looked at again on a later tick
    by_id = {str(c["id"]): c for c in cast}
    corpus = await said_corpus(user)
    said: set = set()

    async def write(hid: str, fields: dict) -> dict:
        card = by_id[hid]
        phys = card.get("physicalCharacteristics") or {}
        if any(was_said(corpus, card, cast, removed_terms(phys.get(k), v, "fit-audit")) for k, v in fields.items()):
            said.add(hid)
            report["entries"].append({"id": hid, "field": "wardrobe", "rule": "fit-audit", "outcome": "left", "why": "already-said"})
            return {"accepted": False, "reason": "already-said"}
        if _busy(user):
            raise RuntimeError("a turn started")
        res = await orwell_engine.record_card_repair(hid, [{"field": k, "rule": "fit-audit", "value": v} for k, v in fields.items()], user=user)
        if isinstance(res, dict) and res.get("accepted"):
            applied = [k for k in fields if k not in (res.get("refused") or [])]
            # the repair write only replaces: a card with no wardrobe at all gets one through the look write
            if "wardrobe" in fields and not phys.get("wardrobe"):
                added = await orwell_engine.record_look_extras(hid, {"wardrobe": fields["wardrobe"]}, user=user)
                if isinstance(added, dict) and added.get("accepted"):
                    applied.append("wardrobe")
            report["entries"] += [{"id": hid, "field": k, "rule": "fit-audit", "outcome": "repaired"} for k in applied]
            if applied:
                try:
                    await _reshoot(hid, card, user)
                except Exception as e:  # failsoft-ok: best-effort-enrichment (the old photo stays)
                    logger.info("[card-repair] re-shoot kick for %s failed: %s", hid, type(e).__name__)
        return res

    result: dict = {}
    try:
        await A.fit_audit_pass([dict(c) for c in cast], llm_fn, write, owner=user, defer=False, report=result)
    except Exception as e:  # failsoft-ok: retried-later (counted below)
        logger.info("[card-repair] outfit audit failed: %s", type(e).__name__)
    tries = int(fit.get("tries") or 0) + 1
    unfinished = not result.get("audit_ok") or any(h not in said for h in result.get("owed") or [])
    if unfinished and tries < FIT_TRIES:
        report["fit"] = {"version": FIT_VERSION, "tries": tries, "nextAt": round(t + _WAITS_S[tries - 1], 3)}
        await _save_async(user, report)
        return "failed"
    report["fit"] = {"version": FIT_VERSION, "done": True, "tries": tries, **({"unfinished": True} if unfinished else {})}
    await _save_async(user, report)
    logger.info("[card-repair] outfit audit over the dealt season done (tries %d%s)", tries, ", unfinished" if unfinished else "")
    return "checked"


async def repair_tick(user: Optional[str], *, now: Optional[float] = None) -> str:
    """One scheduling step: one dealt houseguest. 'idle', 'waiting', 'checked', 'failed' or 'done'. Never raises."""
    try:
        if _busy(user):
            return "waiting"
        from src import orwell_cast_authoring as A
        state = await A.full_cast_for(user)
        if not isinstance(state, dict) or state.get("started") is False:
            return "idle"
        cast = [h for h in state.get("house") or [] if isinstance(h, dict) and h.get("id") and h.get("id") != "player"]
        if not cast:
            return "idle"
        report = load_report(user)
        season = _season(cast)
        if report.get("season") != season or report.get("version") != CHECK_VERSION:
            report = {"season": season, "version": CHECK_VERSION, "guests": {}, "entries": []}
        t = time.time() if now is None else now
        # a card still on genesis's draft belongs to the authoring backfill, not to a repair
        owed = [c for c in cast if c.get("biographyDraft") is not True and not report["guests"].get(str(c["id"]), {}).get("done")]
        if not owed:
            if any(c.get("biographyDraft") is True for c in cast):
                return "done"
            return await _fit_step(user, cast, report, t)
        card = next((c for c in owed if report["guests"].get(str(c["id"]), {}).get("nextAt", 0) <= t), None)
        if card is None:
            return "waiting"
        hid = str(card["id"])
        try:
            entries = await repair_one(user, card, cast)
        except Exception as e:  # failsoft-ok: retried-later (recorded below with a growing wait)
            tries = int(report["guests"].get(hid, {}).get("tries") or 0) + 1
            wait = _WAITS_S[tries - 1] if tries <= len(_WAITS_S) else _STEADY_S
            report["guests"][hid] = {"tries": tries, "nextAt": round(t + wait, 3), "failed": type(e).__name__}
            await _save_async(user, report)
            logger.info("[card-repair] %s not checked (%s): try %d, again in %.0f s", hid, type(e).__name__, tries, wait)
            return "failed"
        report["guests"][hid] = {"done": True}
        report["entries"] += entries
        await _save_async(user, report)
        if len(owed) == 1:
            n = sum(1 for e in report["entries"] if e["outcome"] == "repaired")
            logger.info("[card-repair] season checked: %d found, %d repaired, %d left", len(report["entries"]), n,
                        len(report["entries"]) - n)
        return "checked"
    except Exception as e:  # failsoft-ok: retried-later (the next upgrader tick tries again)
        logger.info("[card-repair] tick skipped: %s", type(e).__name__)
        return "failed"

"""ORW-1289 (TC-3.1 criteria 2 and 4): run the REAL model through the reading call over the labelled corpus, from INSIDE the running app (the app's own default model, endpoint and auth). Admin-only
entry: `POST /api/orwell/admin/reading-corpus` (and the thin script `scripts/_verify_reading_corpus_live.py`). Returns counts and latencies only, never message text or a key."""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import re
import time
from types import SimpleNamespace

from src import ops_run_status

#: the engine disposes of these too (ORW-1291/1292/1294: deal pitches, joining an alliance, promises; ORW-1523: asking for privacy; ORW-1541: confrontations, accused ties, drawing someone out, outed and traded secrets), so they count as game-changing beside the corpus's own committing kinds
DISPOSED_SOCIAL = {"promise", "pitch", "ask-privacy", "confront", "accuse-tie", "confide", "expose", "trade"}
GREEK = ["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf", "Hotel"]
_FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _corpus():
    spec = importlib.util.spec_from_file_location("_reading_corpus_scorer", os.path.join(_FRONTEND, "tests", "_reading_corpus.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def paraphrase_rows() -> list:
    """ORW-1300: ten wordings of each of fourteen intents (test data), labelled like the corpus plus an `intent`."""
    with open(os.path.join(_FRONTEND, "tests", "fixtures", "orw1300_paraphrases.json"), encoding="utf-8") as fh:
        return json.load(fh)["rows"]


def _signature(props: list) -> str:
    """What the first proposal would do, with no message text: kind plus the room, targets and promise/deal sub-kind it names."""
    if not props:
        return "none"
    p = props[0]
    t = p.get("targets") or {}
    parts = [str(p.get("kind")), t.get("room") or "", ",".join(sorted(t.get("ids") or [])), (p.get("promise") or {}).get("what") or "", p.get("dealKind") or "", p.get("socialKind") or ""]
    return "|".join(parts).rstrip("|")


def _would_commit(p: dict, gated) -> bool:
    """A move with no room commits nothing (the scene asks where, ORW-1347): a recall miss, never a wrong commit."""
    if p["kind"] == "move" and not (p.get("targets") or {}).get("room"):
        return False
    if p["kind"] == "promise":  # ORW-899: a promise-kind act commits only what the engine would RECORD (a typed pledge, not a condition, said to someone); the bare kind alone commits nothing
        return bool(_corpus()._promise_commit([p]))
    return p["kind"] in gated


def _harm(read: list, why: list) -> str:
    """How much a wrong commit costs: LOW = only a houseguest called over (they can be waved off); HIGH = the player moved, slept, time or the game moved on, or a pledge or deal was recorded."""
    return "low" if (read[:1] == ["call-over"] or why == ["room-invented"]) and not any(w.startswith("wait") for w in why) else "high"


def parse_flag(text: str) -> tuple:
    """The trigger file's contents: an optional model id and/or the words `confirm` (or `confirm-records`: only deals and pledges; or `confirm-narrow`: only a search that names nobody; or `live`: the turn's own check, the same function the live turn calls) and `baseline`. Empty = the default model, the new reading, no second read."""
    tokens = (text or "").split()
    models = [t for t in tokens if t not in ("confirm", "confirm-records", "confirm-narrow", "live", "baseline", "reading") and re.fullmatch(r"[A-Za-z0-9._:/-]{1,100}", t)]
    return (models[0] if models else None), "live" if "live" in tokens else "narrow" if "confirm-narrow" in tokens else "records" if "confirm-records" in tokens else "confirm" in tokens, "baseline" in tokens


def _got_shape(props: list, why: list) -> dict:
    """ORW-899: what the reading attached beside its act, as shape only (the typed wait, the room), so a run on the stay and private-about rows shows what was read without a second round. Never text."""
    out: dict = {}
    wait = next((p["wait"] for p in props if isinstance(p.get("wait"), dict)), None)
    if wait is not None and not any(w.startswith("wait") for w in why):
        out["gotWait"] = wait
    room = next(((p.get("targets") or {}).get("room") for p in props if (p.get("targets") or {}).get("room")), None)
    if room:
        out["gotRoom"] = room
    return out


def _wrong_commits(rows: list, readings: list, fields: dict, corpus, gated) -> list:
    """Every row behind the wrong-commit count and why: the first act's kind, an invented or wrong wait, or an invented room. Row numbers and typed fields only, never text."""
    out: list = []
    for i, (row, props) in enumerate(zip(rows, readings)):
        act = corpus.judged(props, row)
        why = ["kind"] if not corpus.first_matches(props, row) and act and _would_commit(act, gated) else []
        why += [name for name, hit in (("wait-invented", i in fields["wait"]["invented"]), ("wait-wrong", i in fields["wait"]["wrong"]), ("room-invented", i in fields["callRoomInvented"])) if hit]
        if why:
            out.append({"row": i, "want": row["acts"][0]["kind"], "read": [p["kind"] for p in props], "act": (act or {}).get("kind"), "why": why, "harm": _harm([act["kind"]] if act else [p["kind"] for p in props], why),
                        **({"wantRoom": row["acts"][0]["room"], "gotRoom": ((act or {}).get("targets") or {}).get("room")} if row["acts"][0].get("room") else {}),
                        **({"wantWait": row.get("wait"), "gotWait": next((p["wait"] for p in props if "wait" in p), None)} if any(w.startswith("wait") for w in why) else {}),
                        **_got_shape(props, why)})
    return out


def _with_other_commits(sc: dict, wrong_rows: list) -> dict:
    """ORW-899 / ORW-1603 / ORW-1604: the promise, stay and private-about scorers each count only their own typed field (what would be RECORDED AS A PROMISE, the stay flag, `privateAbout`), so a row the generic scorer
    calls a wrong commit (a pitch on a row labelled talk, a call-over read with an invented room, a wrong wait) was a `harm` row and no wrong commit in `wrongCommits`, and `wrongCommitRows` stayed empty.
    Every generic wrong row not already counted is a wrong commit here too, and no longer counted correct; it carries what was read and why (kinds and reasons, never text)."""
    extra = [w for w in wrong_rows if w["row"] not in sc["wrong"]]
    if not extra:
        return sc
    wrong = sorted(set(sc["wrong"]) | {w["row"] for w in extra})
    lost = sum(1 for w in extra if w["row"] not in sc["missed"])  # a missed row was already not correct; the others were scored right only because their own field was clean
    acts = {**sc.get("wrongActs", {}), **{w["row"]: [{"read": w["read"], "why": w["why"], **{k: w[k] for k in ("gotWait", "gotRoom") if k in w}}] for w in extra}}
    return {**sc, "wrong": wrong, "wrongCommits": len(wrong), "wrongActs": acts, "correct": sc["correct"] - lost, "rate": (sc["correct"] - lost) / sc["n"] if sc["n"] else 0.0}


def _by_intent(rows: list, results: list, corpus) -> dict:
    """Per intent: how many matched the label, and how the ten wordings spread over outcomes (the same-outcome answer)."""
    out: dict = {}
    for row, (r, _ms) in zip(rows, results):
        if "intent" not in row:
            continue
        e = out.setdefault(row["intent"], {"n": 0, "correct": 0, "outcomes": {}})
        e["n"] += 1
        e["correct"] += bool(corpus.first_matches(r["proposals"], row))
        sig = _signature(r["proposals"])
        e["outcomes"][sig] = e["outcomes"].get(sig, 0) + 1
    return out


def gate_pass(changing: list, wrong_commits: int, p95_ms: float, rows: int) -> bool:
    """The owner's bar (2026-12-08): at most 2 percent of all rows commit something wrong and at least 95 percent of the rows labelled with a game-changing kind are read right (taken together). One run's
    verdict; the bar itself is read as the AVERAGE of two runs. The exact-match rate over every kind is reported but does not gate; the 2 s p95 latency limit stays."""
    correct, total = changing
    return bool(total and rows and correct / total >= 0.95 and wrong_commits / rows <= 0.02 and p95_ms <= 2000)


async def run(limit: int = 0, *, call=None, rows: list | None = None, model_override: str | None = None, confirm: bool | str = False, baseline: bool = False, social: bool = False, stay: bool = False, about: bool = False, source: bool = False, promise: bool = False, statement: bool = False) -> dict:
    from core.database import ModelEndpoint, SessionLocal
    from src import reading_call as rc
    from src import reading_baseline, reading_confirm
    from src.agent_loop import _EXTRACTION_UNTRUSTED_FENCE, _HOUSE_ROOMS
    from src.endpoint_resolver import resolve_session_headers
    from src.settings import get_setting
    if call is None:
        from src.llm_core import llm_tool_call_async as call
    corpus = _corpus()
    gated = corpus.COMMITTING | DISPOSED_SOCIAL
    model = str(model_override or get_setting("default_model", "") or "")  # an override is for this run only; no setting changes
    ep_id = str(get_setting("default_endpoint_id", "") or "")
    db = SessionLocal()
    try:
        ep = db.query(ModelEndpoint).filter(ModelEndpoint.id == ep_id).first() if ep_id else None
        url = str(getattr(ep, "base_url", "") or "")
        ep_owner = getattr(ep, "owner", None) or None  # the endpoint's own owner: with none given the resolver looks only at shared rows and finds no key for an owned endpoint
    finally:
        db.close()
    if not (model and url):
        return {"error": "no default model and endpoint configured"}
    headers = resolve_session_headers(SimpleNamespace(endpoint_url=url, model=model, headers=None, owner=ep_owner, endpoint_id=ep_id), ep_owner)  # the app's own auth resolution; never inspected here
    roster = {f"npc:{i + 1}": f"Role {g}" for i, g in enumerate(GREEK)}
    rows = (corpus.rows() if rows is None else rows)[: limit or None]
    sem = asyncio.Semaphore(4)
    results: list = [None] * len(rows)
    confirms = [0, 0]  # [second reads asked, of which failed]

    async def one(i: int, row: dict) -> None:
        async with sem:
            t0 = time.monotonic()
            if baseline:  # today's gates on the same message, for comparison
                r = await reading_baseline.read(row["text"], call=call, names=GREEK, rooms=list(_HOUSE_ROOMS), here=row.get("here") or corpus.HERE, fence=_EXTRACTION_UNTRUSTED_FENCE, url=url, model=model, headers=headers)
            else:
                r = await rc.read(row["text"], call=call, roster=roster, world_block=row.get("world") or "", rooms=list(_HOUSE_ROOMS), here=row.get("here") or corpus.HERE, url=url, model=model, headers=headers, timeout_s=20.0)
            if confirm == "live" and not baseline and r["outcome"] == "read":  # ORW-1300: the turn's own check (reading_turn._check_nameless_search), so a run measures what a turn does
                from src import reading_turn
                r = await reading_turn._check_nameless_search(row["text"], r, call=call, roster=roster, user=None, kw={"url": url, "model": model, "headers": headers})
            elif confirm and not baseline and r["outcome"] == "read":
                c = await reading_confirm.confirm(row["text"], r["proposals"], call=call, roster=roster, changing=reading_confirm.NARROW_KINDS if confirm == "narrow" else reading_confirm.RECORD_KINDS if confirm == "records" else rc.GAME_CHANGING | {"wait"}, url=url, model=model, headers=headers)
                r = {**r, "proposals": c["proposals"]}
                confirms[0] += c["asked"]
                confirms[1] += c["failed"]
            results[i] = (r, (time.monotonic() - t0) * 1000.0)

    await asyncio.gather(*(one(i, r) for i, r in enumerate(rows)))
    correct = wrong = fb = 0
    errors: dict = {}  # why the calls failed: class, status and a short detail, counted (never a key, never message text)
    first_error = None
    misses: list = []
    outcomes: dict = {}
    fields = corpus.field_scores(rows, [r["proposals"] for r, _ms in results])  # ORW-1521: wait, private and the call-over room
    for i, (row, (r, _ms)) in enumerate(zip(rows, results)):
        props = r["proposals"]
        outcomes[r["outcome"]] = outcomes.get(r["outcome"], 0) + 1
        fb += r["outcome"] != "read"
        if r.get("error"):
            first_error = first_error or r["error"]
            errors[r["error"]] = errors.get(r["error"], 0) + 1
        ok = corpus.first_matches(props, row)
        act = corpus.judged(props, row)
        correct += ok
        if not ok:
            misses.append({"row": i, "want": row["acts"][0]["kind"], "got": props[0]["kind"] if props else None, "outcome": r["outcome"],
                           **({"unsure": props[0]["unsure"]} if props and props[0].get("unsure") else {}),
                           "read": [p["kind"] for p in props]})  # what the model meant but would not vouch for
            wrong += bool(act and _would_commit(act, gated))
        if i in fields["commits"] and (ok or not (act and _would_commit(act, gated))):
            wrong += 1  # ORW-1521: an invented or wrong-length wait, or an invented room, changes the game too (a row counts once)
    wrong_commits = _wrong_commits(rows, [r["proposals"] for r, _ms in results], fields, corpus, gated)
    by_kind: dict = {}  # per labelled kind [correct, total]: the owner's bar reads the game-changing kinds on their own
    for row, (r, _ms) in zip(rows, results):
        k = by_kind.setdefault(row["acts"][0]["kind"], [0, 0])
        k[0] += bool(corpus.first_matches(r["proposals"], row))
        k[1] += 1
    lat = sorted(ms for _, ms in results)
    changing = [sum(v[i] for k, v in by_kind.items() if k in gated) for i in (0, 1)]  # [correct, total]
    n = len(rows)
    p95 = lat[min(n - 1, int(n * 0.95))] if n else 0.0
    rate = correct / n if n else 0.0
    moved = [i for i, row in enumerate(rows) if row["acts"][0]["kind"] in reading_baseline.MOVEMENT_KINDS]
    wrong_rows = _wrong_commits(rows, [r["proposals"] for r, _ms in results], fields, corpus, gated)
    kind_only = [i for i, (row, (r, _ms)) in enumerate(zip(rows, results))  # ORW-899: promise-kind reads on a row that is not labelled promise that record nothing (kept as its own signal: a drift toward reading everything as a promise stays visible)
                 if (act := corpus.judged(r["proposals"], row)) and act["kind"] == "promise" and not corpus.first_matches(r["proposals"], row) and not _would_commit(act, gated)]
    if social:  # ORW-1541: the social rows are scored by their own rules (socialKind enforced; a social act anywhere in the reading counts), not the generic scorer
        sc = corpus.social_score_rows(rows, [r["proposals"] for r, _ms in results])
        correct, wrong, rate, wrong_commits = sc["correct"], sc["wrongCommits"], round(sc["correct"] / n, 4) if n else 0.0, [{"row": i, "acts": sc["wrongActs"].get(i, [])} for i in sc["wrong"]]  # the act the reading returned for that fixture row (fixture lines, never player text)
    if stay:  # ORW-1603: the stay-plea rows are scored by the typed flag alone (set exactly when labelled), not by the first act
        sc = corpus.stay_score_rows(rows, [r["proposals"] for r, _ms in results])
        sc = _with_other_commits(sc, wrong_rows)
        correct, wrong, rate, wrong_commits = sc["correct"], sc["wrongCommits"], round(sc["correct"] / n, 4) if n else 0.0, [{"row": i, "acts": sc["wrongActs"].get(i, [])} for i in sc["wrong"]]  # the act the reading returned for that fixture row (fixture lines, never player text)
    if promise:  # ORW-899: the promise rows are scored by what the engine would record alone (the kind and who it was said to, or nothing); a false pledge is a wrong commit
        sc = corpus.promise_score_rows(rows, [r["proposals"] for r, _ms in results])
        sc = _with_other_commits(sc, wrong_rows)
        correct, wrong, rate, wrong_commits = sc["correct"], sc["wrongCommits"], round(sc["correct"] / n, 4) if n else 0.0, [{"row": i, "acts": sc["wrongActs"].get(i, [])} for i in sc["wrong"]]  # the act the reading returned for that fixture row (fixture lines, never player text)
    if about:  # ORW-1604: the private-about rows are scored by the typed `privateAbout` alone (the labelled id, or none), not by the first act
        sc = corpus.about_score_rows(rows, [r["proposals"] for r, _ms in results])
        sc = _with_other_commits(sc, wrong_rows)
        correct, wrong, rate, wrong_commits = sc["correct"], sc["wrongCommits"], round(sc["correct"] / n, 4) if n else 0.0, [{"row": i, "acts": sc["wrongActs"].get(i, [])} for i in sc["wrong"]]  # the act the reading returned for that fixture row (fixture lines, never player text)
    if source:  # ORW-1678: the source rows are scored by the typed source act alone (kind, named ids, decline), not by the first act
        sc = corpus.source_score_rows(rows, [r["proposals"] for r, _ms in results])
        correct, wrong, rate, wrong_commits = sc["correct"], sc["wrongCommits"], round(sc["correct"] / n, 4) if n else 0.0, [{"row": i, "acts": sc["wrongActs"].get(i, [])} for i in sc["wrong"]]  # the act the reading returned for that fixture row (fixture lines, never player text)
    if statement:  # ORW-781: the claim rows are scored by the typed `statement` alone (exactly the labelled one, or none), not by the first act
        sc = corpus.statement_score_rows(rows, [r["proposals"] for r, _ms in results])
        correct, wrong, rate, wrong_commits = sc["correct"], sc["wrongCommits"], round(sc["correct"] / n, 4) if n else 0.0, [{"row": i, "acts": sc["wrongActs"].get(i, [])} for i in sc["wrong"]]  # the act the reading returned for that fixture row (fixture lines, never player text)
    return {"baseline": baseline, "movement": [sum(bool(corpus.first_matches(results[i][0]["proposals"], rows[i])) for i in moved), len(moved)],
            "movementWrongCommits": sum(1 for w in wrong_rows if w["act"] in reading_baseline.MOVEMENT_KINDS),
            "harm": {h: sum(1 for w in wrong_rows if w["harm"] == h) for h in ("high", "low")}, "kindOnlyMisreads": kind_only, "model": model, "confirm": confirm, "confirmAsked": confirms[0], "confirmFailed": confirms[1], "n": n, "correct": correct, "rate": round(rate, 4), "wrongCommits": wrong, "fallbacks": fb, "outcomes": outcomes, "firstError": first_error, "errors": dict(sorted(errors.items(), key=lambda kv: -kv[1])[:5]), "p50Ms": round(lat[n // 2]) if n else 0,
            "p95Ms": round(p95), "byKind": by_kind, "fields": fields, "byIntent": _by_intent(rows, results, corpus), "misses": misses, "wrongCommitRows": wrong_commits, "gameChanging": changing, "gatePass": gate_pass(changing, wrong, p95, n)}


NEAR_MISS_FLAG = "reading-nearmiss-requested"
NEAR_MISS_RESULT = "reading-nearmiss-result.json"


async def run_claim_bed(*, call=None, model_override: str | None = None) -> dict:
    """ORW-1651: score the claim-bed rows (tests/fixtures/orw1651_claim_bed.json: real claims and near misses) through the reading call; the usual result, whose `wrongCommits` must be 0 for claims. Row numbers only."""
    return await run(0, call=call, rows=_corpus().claim_bed_rows(), model_override=model_override)


async def run_near_miss(*, call=None, model_override: str | None = None, reader: str = "baseline") -> dict:
    """ORW-1300: score the small near-miss set (tests/fixtures/orw1300_near_misses.json) through the act-first baseline reader (`reader="baseline"`, the default) or the reading call (`reader="reading"`),
    with the corpus's own scoring. The numbers to read are `wrongCommits` (a commit on a row that must commit nothing, or the wrong act) and `rate` (correct share)."""
    ev = await run(0, call=call, rows=_corpus().near_miss_rows(), model_override=model_override, baseline=(reader != "reading"))
    if "error" not in ev:
        ev["reader"] = reader
    return ev


REQUEST_FLAG = "reading-corpus-requested"
RESULT_FILE = "reading-corpus-result.json"
PARAPHRASE_FLAG = "reading-paraphrase-requested"
PARAPHRASE_RESULT = "reading-paraphrase-result.json"


async def serve_ops_flag(ops_dir: str, *, call=None) -> bool:
    """Ops-file trigger (no admin login needed): when `<ops_dir>/reading-corpus-requested` exists, delete it, run the corpus inside this app and write `<ops_dir>/reading-corpus-result.json`
    (counts, outcomes, misses, latencies, verdict; no message text, no key). Returns True when it ran. Never raises."""
    return await _serve(ops_dir, REQUEST_FLAG, RESULT_FILE, lambda model, conf, base: run(0, call=call, model_override=model, confirm=conf, baseline=base))


async def serve_near_miss_flag(ops_dir: str, *, call=None) -> bool:
    """ORW-1300: ops trigger `reading-nearmiss-requested` (optional words: a model id, and `reading` to score the reading call instead of the act-first baseline). With `reading` it ALSO scores the ORW-1651 claim-bed rows (result key `claimBed`; its `wrongCommits` must be 0). Writes `reading-nearmiss-result.json`."""
    flag = os.path.join(ops_dir, NEAR_MISS_FLAG)
    if not os.path.exists(flag):
        return False
    try:
        with open(flag, encoding="utf-8", errors="replace") as fh:
            words = fh.read(500).split()
    except OSError:
        return False
    reader = "reading" if "reading" in words else "baseline"

    async def near_and_claims(model, conf, base) -> dict:
        ev = await run_near_miss(call=call, model_override=model, reader=reader)
        if reader == "reading" and "error" not in ev:  # ORW-1651: the same run also scores the claim-bed rows (the baseline reader has no claim kind, so only the reading is asked)
            ev["claimBed"] = await run_claim_bed(call=call, model_override=model)
        return ev

    return await _serve(ops_dir, NEAR_MISS_FLAG, NEAR_MISS_RESULT, near_and_claims)


async def serve_paraphrase_flag(ops_dir: str, *, call=None) -> bool:
    """ORW-1300: one trigger, three answers (396 paid calls): the labelled corpus (the bar), the 140 paraphrases (does wording matter), the 36 social-act rows (ORW-1541) the 20 stay-plea rows (ORW-1603) and the 20 private-about rows (ORW-1604), the last three reported separately. Writes `reading-paraphrase-result.json`."""
    async def both(model, conf, base) -> dict:
        corpus_ev = await run(0, call=call, model_override=model, confirm=conf, baseline=base)
        return {"pass": bool(corpus_ev.get("gatePass")), "corpus": corpus_ev, "paraphrases": await run(0, call=call, rows=paraphrase_rows(), model_override=model, confirm=conf, baseline=base),
                "social": await run(0, call=call, rows=_corpus().social_rows(), model_override=model, confirm=conf, baseline=base, social=True),
                "stay": await run(0, call=call, rows=_corpus().stay_rows(), model_override=model, confirm=conf, baseline=base, stay=True),
                "about": await run(0, call=call, rows=_corpus().about_rows(), model_override=model, confirm=conf, baseline=base, about=True),
                "source": await run(0, call=call, rows=_corpus().source_rows(), model_override=model, confirm=conf, baseline=base, source=True),
                "promise": await run(0, call=call, rows=_corpus().promise_rows(), model_override=model, confirm=conf, baseline=base, promise=True),
                "statement": await run(0, call=call, rows=_corpus().statement_rows(), model_override=model, confirm=conf, baseline=base, statement=True)}  # ORW-781: the claim rows, reported separately; a statement on a question or hypothetical is a wrong commit. # ORW-899: the 35 promise rows, reported separately (bare reassurances that must be recorded; chatter, hedges and conditions that must not); ORW-1604: the 20 private-about rows, reported separately; ORW-1603: the 20 stay-plea rows, reported separately; `pass` is the bar, read from the corpus alone; ORW-1541: the 36 social-act rows (confront, accuse-tie, confide, expose, trade, form-alliance and their near misses) are reported on their own, with their own wrong-commit and recall counts                "statement": await run(0, call=call, rows=_corpus().statement_rows(), model_override=model, confirm=conf, baseline=base, statement=True)}  # ORW-781: the claim rows, reported separately; a statement on a question or hypothetical is a wrong commit. ORW-1604: the 20 private-about rows, reported separately; ORW-1603: the 20 stay-plea rows, reported separately; `pass` is the bar, read from the corpus alone; ORW-1541: the 36 social-act rows (confront, accuse-tie, confide, expose, trade, form-alliance and their near misses) are reported on their own, with their own wrong-commit and recall counts
    return await _serve(ops_dir, PARAPHRASE_FLAG, PARAPHRASE_RESULT, both)


async def _serve(ops_dir: str, flag_name: str, result_name: str, work) -> bool:
    flag = os.path.join(ops_dir, flag_name)
    if not os.path.exists(flag):
        return False
    try:
        with open(flag, encoding="utf-8", errors="replace") as fh:
            model, conf, base = parse_flag(fh.read(500))
        os.remove(flag)  # consumed first: one request, one run
    except OSError:
        return False
    ops_run_status.started(ops_dir, result_name)
    try:
        ev = await work(model, conf, base)
    except Exception as e:  # failsoft-ok: the reason (class only) is the result
        ev = {"error": type(e).__name__}
    ev["finishedAt"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    tmp = os.path.join(ops_dir, result_name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(ev, fh, indent=1)
        os.replace(tmp, os.path.join(ops_dir, result_name))
    except OSError:
        return False
    return True


async def watch_ops_flag(interval_s: float = 5.0) -> None:
    """Startup task: poll for the request flag for the life of the app."""
    from routes.admin_update_routes import _ops_dir
    for name in (RESULT_FILE, PARAPHRASE_RESULT):
        ops_run_status.mark_interrupted(_ops_dir(), name)
    while True:
        try:
            await serve_ops_flag(_ops_dir())
            await serve_paraphrase_flag(_ops_dir())
            await serve_near_miss_flag(_ops_dir())
        except Exception:  # failsoft-ok: a watcher never dies on one bad pass
            pass
        await asyncio.sleep(interval_s)

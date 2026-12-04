"""ORW-1490 part 1: the photos of a season already dealt. An unverified photo stored before ORW-1456 has no stored check
facts, so nothing ever looked at it again. Its facts are now built from the houseguest's portrait prompt as it stands (the
engine's public prompt, parsed by the check's own `facts_from_prompt`), and the ORW-1456 re-check judges it with the same
waits. Never during a turn or a cast generation; every outcome recorded; no silent skip. The image provider and the check
are faked (no network, no spend); invented ids and wording only.
"""
import asyncio
import importlib
import json

from tests.test_orw384_photo_check import V3, _run, _store, env  # noqa: F401

P = importlib.import_module("src.orwell_portraits")
C = importlib.import_module("src.orwell_portrait_check")
E = importlib.import_module("src.orwell_engine")
U = importlib.import_module("src.orwell_portrait_upgrade")
L = importlib.import_module("src.orwell_sync_ledger")
SID = P._safe_id("npc:1")
HOUSE = [{"id": "npc:1", "name": "Zorvan", "secretGoal": "HIDDEN-FIELD-SENTINEL"}]
FAR = 10 ** 10


def _looks(monkeypatch, verdicts):
    calls = []

    async def look(png, facts, user):
        calls.append(dict(facts))
        return verdicts.pop(0) if verdicts else None
    monkeypatch.setattr(C, "check_portrait", look)
    return calls


def _prompts(monkeypatch, prompt=V3, exc=None):
    reads = []

    async def fake(hid, user=None):
        reads.append(hid)
        if exc:
            raise exc
        return {"houseguestId": hid, "name": "Zorvan", "prompt": prompt}
    monkeypatch.setattr(E, "get_portrait_prompt", fake)
    return reads


def _legacy_unverified(monkeypatch):
    """A photo stored the old way: kept unverified, no facts with it."""
    _looks(monkeypatch, [None])
    _store()
    m = P.load_manifest("u")
    m[SID].pop("recheck")
    P._save_manifest("u", m)
    assert m[SID]["checkUnverified"] is True


def _entry():
    return P.load_manifest("u")[SID]


def test_a_dealt_unverified_photo_gets_its_facts_from_the_card_and_is_judged(env, monkeypatch):
    _legacy_unverified(monkeypatch)
    reads = _prompts(monkeypatch)
    assert P.legacy_recheck_ids(P.load_manifest("u")) == [SID]
    assert _run(P.seed_legacy_rechecks("u", HOUSE)) == [(SID, "queued")]
    assert reads == ["npc:1"]
    assert _entry()["recheck"]["facts"] == {k: v for k, v in C.facts_from_prompt(V3).items()}
    assert P.recheck_report("u")[SID]["outcome"] == "queued"
    calls = _looks(monkeypatch, [{"ok": True, "problems": []}])
    assert _run(P.recheck_unverified("u")) == [(SID, "passed")]         # due at once: it has waited since the deal
    assert calls == [C.facts_from_prompt(V3)]
    e = _entry()
    assert e["check"]["ok"] is True and e["check"]["rechecked"] is True and "checkUnverified" not in e
    assert P.recheck_report("u")[SID]["outcome"] == "passed"
    assert len(env.shots) == 1                                           # looks only, no image


def test_a_late_failure_uses_only_the_reshoot_the_season_still_allows(env, monkeypatch):
    _legacy_unverified(monkeypatch)
    _prompts(monkeypatch)
    _run(P.seed_legacy_rechecks("u", HOUSE))
    _looks(monkeypatch, [{"ok": False, "problems": ["wrong-clothes"]}])
    assert _run(P.recheck_unverified("u")) == [(SID, "retry-owed")]     # one shot so far: the ORW-1205 retry is still there
    assert SID in P.check_retry_ids(P.load_manifest("u"))
    assert P.recheck_report("u")[SID] == {**P.recheck_report("u")[SID], "outcome": "retry-owed", "problems": ["wrong-clothes"]}


def test_a_photo_that_had_its_reshoot_gets_no_new_allowance(env, monkeypatch):
    _legacy_unverified(monkeypatch)
    from src import orwell_warm_ledger

    def two_shots(p):
        p["npcs"][SID] = {**(p["npcs"].get(SID) or {}), "shots": 2}
    orwell_warm_ledger.update_photos("u", P._photo_season("u"), two_shots)
    _prompts(monkeypatch)
    _run(P.seed_legacy_rechecks("u", HOUSE))
    assert _entry()["recheck"]["reshot"] is True
    _looks(monkeypatch, [{"ok": False, "problems": ["wrong-clothes"]}])
    assert _run(P.recheck_unverified("u")) == [(SID, "failed")]
    assert "checkRetryOwed" not in _entry() and SID not in P.check_retry_ids(P.load_manifest("u"))


def test_a_card_changed_since_the_photo_is_recorded_not_guessed(env, monkeypatch):
    _legacy_unverified(monkeypatch)
    _prompts(monkeypatch, prompt=V3.replace("white oxford", "blue denim"))
    calls = _looks(monkeypatch, [])
    assert _run(P.seed_legacy_rechecks("u", HOUSE, now=1000)) == [(SID, "cannot")]
    assert P.recheck_report("u")[SID]["why"] == "card-changed-since-the-photo"
    assert "recheck" not in _entry() and calls == []
    assert _run(P.seed_legacy_rechecks("u", HOUSE, now=1001)) == []      # waits before trying again
    assert _run(P.seed_legacy_rechecks("u", HOUSE, now=1000 + 301)) == [(SID, "cannot")]
    assert _entry()["recheckSeed"]["tries"] == 2


def test_no_prompt_and_not_in_the_house_are_recorded_with_why(env, monkeypatch):
    _legacy_unverified(monkeypatch)
    _prompts(monkeypatch, exc=RuntimeError("engine down"))
    assert _run(P.seed_legacy_rechecks("u", HOUSE, now=1)) == [(SID, "cannot")]
    assert P.recheck_report("u")[SID]["why"] == "prompt-read-failed:RuntimeError"
    assert _run(P.seed_legacy_rechecks("u", [], now=FAR)) == [(SID, "cannot")]
    assert P.recheck_report("u")[SID]["why"] == "not-in-the-house"


def test_never_during_a_turn_or_a_cast_generation(env, monkeypatch):
    _legacy_unverified(monkeypatch)
    reads = _prompts(monkeypatch)
    tok = L.begin_turn("u")
    try:
        assert _run(P.seed_legacy_rechecks("u", HOUSE)) == []
    finally:
        L.end_turn("u", tok)
    P._INFLIGHT[P._safe_user("u")] = True
    try:
        assert _run(P.seed_legacy_rechecks("u", HOUSE)) == []
    finally:
        P._INFLIGHT.clear()
    assert reads == []
    assert _run(P.seed_legacy_rechecks("u", HOUSE)) == [(SID, "queued")]
    calls = _looks(monkeypatch, [{"ok": True, "problems": []}])
    tok = L.begin_turn("u")
    try:
        assert _run(P.recheck_unverified("u", now=FAR)) == []
    finally:
        L.end_turn("u", tok)
    assert calls == []
    assert _run(P.recheck_unverified("u", now=FAR)) == [(SID, "passed")]


def test_nothing_to_repair_costs_no_call(env, monkeypatch):
    _looks(monkeypatch, [{"ok": True, "problems": []}])
    _store()                                                             # a verified photo
    reads = _prompts(monkeypatch)
    calls = _looks(monkeypatch, [])
    assert _run(P.seed_legacy_rechecks("u", HOUSE)) == [] and _run(P.recheck_unverified("u", now=FAR)) == []
    assert reads == [] and calls == []


def test_an_unreadable_photo_is_recorded_and_retried(env, monkeypatch):
    _legacy_unverified(monkeypatch)
    _prompts(monkeypatch)
    _run(P.seed_legacy_rechecks("u", HOUSE))
    (P.user_portrait_dir("u") / _entry()["file"]).unlink()
    _looks(monkeypatch, [])
    assert _run(P.recheck_unverified("u", now=FAR)) == [(SID, "cannot")]
    assert P.recheck_report("u")[SID]["why"] == "photo-file-unreadable"
    assert _entry()["recheck"]["tries"] == 1


def test_no_hidden_card_field_reaches_the_record(env, monkeypatch):
    _legacy_unverified(monkeypatch)
    _prompts(monkeypatch)
    _run(P.seed_legacy_rechecks("u", HOUSE))
    blob = json.dumps(P.load_manifest("u")) + json.dumps(P.recheck_report("u"))
    assert "HIDDEN-FIELD-SENTINEL" not in blob and "secretGoal" not in blob


def test_the_upgrader_seeds_from_the_live_house(monkeypatch):
    seen = []

    async def seed(user, house, now=None, limit=1):
        seen.append([h["id"] for h in house])
        return []

    async def recheck(user, now=None, limit=1):
        return []

    async def state(user=None):
        return {"started": True, "house": [{"id": "npc:1", "name": "A"}], "player": {"name": "P"}}
    monkeypatch.setattr(P, "seed_legacy_rechecks", seed)
    monkeypatch.setattr(P, "recheck_unverified", recheck)
    monkeypatch.setattr(P, "image_gen_disabled", lambda: False)
    monkeypatch.setattr(P, "load_manifest", lambda user: {})
    monkeypatch.setattr(E, "get_game_state", state)
    asyncio.new_event_loop().run_until_complete(U.upgrade_tick("u-1490"))
    assert seen == [["npc:1"]]

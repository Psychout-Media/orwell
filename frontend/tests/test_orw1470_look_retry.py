"""ORW-1470 (Kevin 12-04: "If something fails it doesn't fail and avoid. It must fail and retry."): a look that fails its check is retried through the
shared policy until it is right, and a look that still fails keeps the seeded brief only IN PLACE while the persisted retry list asks for the real fields
again. Fakes only: no model, no network, no engine."""
import json

import pytest

from conftest import _run  # noqa: E402
from src import log_rings
from src import orwell_cast_authoring as ca
from src import orwell_retry_policy as rp

@pytest.fixture(autouse=True)
def _own_retry_list(tmp_path, monkeypatch):
    monkeypatch.setattr(rp, "RETRY_LIST_PATH", tmp_path / "retry_list.json")  # one list per test, so parallel workers never share it


_NPC = {"biography": "A seeded floor biography that the engine keeps when the writer omits its own.", "id": "npc:1", "age": 22, "presentation": "western ranch",
        "physicalCharacteristics": {"hair": "short brown hair", "heightBuild": "tall and lean", "style": "x", "distinguishingMark": "none notable"}}
_GOOD_CAM = "leans in with a half smile; at the kitchen counter."
_BAD_CAM = "kitchen and also the backyard"


def _pc(**kw):
    pc = {"heightBuild": "tall and lean", "skinTone": "tan", "hair": "short brown hair", "facialFeatures": "a square jaw", "distinguishingMark": "none notable",
          "ageLook": "youthful", "style": "a pearl-snap shirt and boots", "wardrobe": ["pearl-snap shirt", "worn boots"], "onCamera": _GOOD_CAM}
    pc.update(kw)
    return pc


def _profile(**kw):
    return json.dumps({"biography": "A blunt rancher from Texas who came up the hard way and never lost the habit of an early start. Friends call him loyal to a fault, and he would rather lose a bet than a friend.", "vocation": "rancher",
                       "physicalCharacteristics": _pc(**kw)})


def _author(replies, monkeypatch):
    seen, calls, written = [], [], []
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda cls, exc, **kw: seen.append((cls, str(exc), kw)))

    async def llm_fn(messages):
        calls.append(messages)
        return replies[min(len(calls) - 1, len(replies) - 1)]

    async def write_fn(p):
        written.append(p)
        return {"accepted": True}
    _run(ca.author_cast([dict(_NPC)], llm_fn, write_fn))
    return seen, calls, written


def _listed():
    return [f for f in rp.open_faults() if f["kind"] == ca.LOOK_KIND]


def test_a_look_still_failing_after_the_strict_retry_is_asked_again_until_right(monkeypatch):
    """Before: one strict retry and one repair, then the seeded brief stood for good. Now the third attempt (a strict retry after a wait) lands."""
    bad, good = _profile(onCamera=_BAD_CAM), _profile()
    seen, calls, written = _author([bad, bad, json.dumps({}), good], monkeypatch)
    assert len(calls) == 4  # first draft, strict retry, targeted repair (nothing usable), strict retry after a wait
    assert written and written[-1]["physicalCharacteristics"]["onCamera"] == _GOOD_CAM
    fixed = [s for s in seen if s[0] == "cast-authoring:look-retry"]
    assert [s[2]["outcome"] for s in fixed] == [log_rings.OUTCOME_FIXED]
    assert not _listed()
    assert not [s for s in seen if s[2].get("corrected") == "seeded-brief"]


def test_each_retry_names_what_is_still_wrong(monkeypatch):
    bad = _profile(onCamera=_BAD_CAM)
    _, calls, _ = _author([bad, bad, json.dumps({}), _profile()], monkeypatch)
    strict = calls[3][-1]["content"]
    assert "rejected (look:" in strict  # the corrective note from the shared policy
    assert json.loads(calls[3][-2]["content"])["physicalCharacteristics"]["onCamera"] == _BAD_CAM  # the draft rides along to be fixed


def test_a_look_that_never_passes_keeps_the_brief_in_place_and_goes_on_the_retry_list(monkeypatch):
    bad = _profile(onCamera=_BAD_CAM)
    seen, calls, written = _author([bad], monkeypatch)
    assert len(calls) == 5  # first draft + 4 policy attempts (strict, repair, strict, repair)
    assert "onCamera" not in written[-1]["physicalCharacteristics"]  # the fallback is in place for now
    pend = [s for s in seen if s[0] == "cast-authoring:look-retry"]
    assert [s[2]["outcome"] for s in pend] == [log_rings.OUTCOME_PENDING] and pend[0][2]["corrected"] == "seeded-brief"
    items = _listed()
    assert len(items) == 1 and items[0]["item"] == "npc:1" and items[0]["status"] == "pending"
    (it,) = [v for v in rp._load().values() if v["kind"] == ca.LOOK_KIND]
    assert it["payload"]["fields"]["onCamera"] == ["oncamera-scene"]  # field names and rule codes only: never cast text


def test_the_attempt_cap_stops_the_inline_retries(monkeypatch):
    monkeypatch.setattr(ca, "_ATTEMPT_CAP", 3)
    bad = _profile(onCamera=_BAD_CAM)
    _, calls, _ = _author([bad], monkeypatch)
    assert len(calls) == 3  # the per-season attempt cap still bounds the inline phase; the retry list carries on after it
    assert len(_listed()) == 1


# -- the retry-list handler -----------------------------------------------------------------------------------------------

def _house(**pc):
    return {"started": True, "house": [{**_NPC, "physicalCharacteristics": _pc(**pc)}]}


def _handler_env(monkeypatch, reply, *, state=None, look_ok=True, profile_ok=True):
    out = {"look": [], "profile": [], "reshoot": []}

    async def cast_for(owner):
        return _house() if state is None else state

    async def resolve(owner, **k):
        async def llm(messages):
            return reply
        return llm

    async def look(hid, fields, user=None):
        out["look"].append((hid, fields))
        return {"accepted": look_ok}

    async def prof(p, user=None):
        out["profile"].append(p)
        return {"accepted": profile_ok}
    from src import orwell_engine, orwell_portraits
    monkeypatch.setattr(ca, "pipeline_cast_for", cast_for)
    monkeypatch.setattr(ca, "resolve_authoring_llm_fn", resolve)
    monkeypatch.setattr(orwell_engine, "record_look_extras", look)
    monkeypatch.setattr(orwell_engine, "record_cast_profile", prof)
    monkeypatch.setattr(orwell_portraits, "kickoff_authored_reshoot", lambda hid, owner: out["reshoot"].append(hid))
    return out


def test_the_handler_wins_the_field_back_writes_it_and_reshoots(monkeypatch):
    out = _handler_env(monkeypatch, json.dumps({"onCamera": _GOOD_CAM}))
    _run(ca._redo_look_card("u", "npc:1", {"fields": {"onCamera": ["oncamera-scene"]}}))
    assert out["look"] == [("npc:1", {"onCamera": _GOOD_CAM})] and out["reshoot"] == ["npc:1"]


def test_the_handler_fails_while_the_reply_still_breaks_the_rule(monkeypatch):
    out = _handler_env(monkeypatch, json.dumps({"onCamera": _BAD_CAM}))
    with pytest.raises(rp.RetryFailure):
        _run(ca._redo_look_card("u", "npc:1", {"fields": {"onCamera": ["oncamera-scene"]}}))
    assert not out["look"] and not out["reshoot"]


def test_the_handler_fails_when_the_engine_refuses_the_write(monkeypatch):
    _handler_env(monkeypatch, json.dumps({"onCamera": _GOOD_CAM}), look_ok=False)
    with pytest.raises(rp.RetryFailure):
        _run(ca._redo_look_card("u", "npc:1", {"fields": {"onCamera": ["oncamera-scene"]}}))


def test_hair_goes_back_through_the_profile_write(monkeypatch):
    out = _handler_env(monkeypatch, json.dumps({"hair": "short dark brown hair"}))
    _run(ca._redo_look_card("u", "npc:1", {"fields": {"hair": ["gray-hair-young"]}}))
    assert out["profile"] and out["profile"][0]["physicalCharacteristics"]["hair"] == "short dark brown hair" and not out["look"]


def test_the_handler_drops_an_item_that_no_longer_applies(monkeypatch):
    _handler_env(monkeypatch, "{}", state={"started": True, "house": []})
    with pytest.raises(rp.Obsolete):
        _run(ca._redo_look_card("u", "npc:1", {"fields": {"onCamera": ["oncamera-scene"]}}))
    with pytest.raises(rp.Obsolete):
        _run(ca._redo_look_card("u", "npc:1", {}))


def test_the_worker_closes_the_item_once_the_handler_is_right(monkeypatch):
    _handler_env(monkeypatch, json.dumps({"onCamera": _GOOD_CAM}))
    seen = []
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda cls, exc, **kw: seen.append((cls, kw)))
    rp.enqueue(ca.LOOK_KIND, "u", "npc:1", payload={"fields": {"onCamera": ["oncamera-scene"]}}, delay_s=0)
    res = _run(rp.drain_once())
    assert list(res.values()) == ["fixed"] and not _listed()
    assert [kw["outcome"] for _, kw in seen] == [log_rings.OUTCOME_FIXED]

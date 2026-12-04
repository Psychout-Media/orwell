"""ORW-1481: a field the authoring parse floors or identity lint drop (or swap for the seeded value) is re-asked through the shared retry policy
until it is right; a card still failing is written with its substitute and listed on the persisted retry list. No floor or check is loosened.
Roles only; no names."""
import asyncio
import copy
import json

import pytest

from src import orwell_cast_authoring as A
from src import orwell_cast_gate as G
from src import orwell_retry_policy as RP

USER = "u-1481"
BIO = "A blunt welder from a northern city who came up the hard way. Friends call this houseguest loyal to a fault."
PHYS = {"heightBuild": "stocky and powerful", "skinTone": "warm tan complexion", "hair": "a close-cropped fade",
        "facialFeatures": "a square jaw", "distinguishingMark": "none notable", "ageLook": "settled, thirties", "style": "sturdy workwear"}
GOOD = {"biography": BIO, "vocation": "welder", "physicalCharacteristics": PHYS,
        "secrets": ["is in real financial trouble back home", "recognized another houseguest from before"],
        "trueGoals": ["reach the end quietly"], "weakness": "is too loyal once committed"}
INLINE = 1 + RP.IMMEDIATE_RETRIES + A.FIELD_REASK_BACKOFF_RETRIES  # the re-ask's calls when every one fails


@pytest.fixture(autouse=True)
def _clean():
    A._attempt_ledger.clear()
    A._FIELD_FAULTS.clear()
    yield
    A._attempt_ledger.clear()
    A._FIELD_FAULTS.clear()


def _with(**kw):
    d = copy.deepcopy(GOOD)
    for k, v in kw.items():
        if v is None:
            d.pop(k, None)
        else:
            d[k] = v
    return json.dumps(d)


def _author(replies, npc=None, **kw):
    """Run author_cast for one houseguest; the stub answers `replies` in order, then repeats the last one."""
    sent, writes = [], []

    async def llm_fn(messages):
        sent.append(messages)
        return replies[min(len(sent), len(replies)) - 1]

    async def write_fn(p):
        writes.append(copy.deepcopy(p))
        return {"accepted": True}

    n = asyncio.run(A.author_cast([dict(npc or {"id": "npc:1"})], llm_fn, write_fn, user=USER, **kw))
    return n, sent, writes


def _listed():
    # ORW-1483 lists a card whose look still lacks wardrobe / onCamera / photoHair (reason look-missing; these stubs never author the look stage). That is its own
    # item, asserted in test_orw1483_persisted_authoring_retries.py; every other listed item is still compared exactly.
    return [(f["kind"], f["item"]) for f in RP.open_faults() if f["reason"] != "look-missing"]


# -- the pure parts --------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("reply,field,code", [
    (_with(biography="Too short."), "biography", "bio-floor"),
    (_with(physicalCharacteristics={k: v for k, v in PHYS.items() if k != "hair"}), "physicalCharacteristics", "look-partial"),
    (_with(vocation="x" * (A._VOCATION_MAX_CHARS + 1)), "vocation", "vocation-floor"),
    (_with(voice={"register": "polished"}), "voice", "voice-floor"),
    (_with(secrets=["shy", "rich"]), "secrets", "secrets-floor"),
    (_with(weakness="pride"), "weakness", "weakness-floor"),
])
def test_every_parse_floor_is_a_named_fault(reply, field, code):
    assert A.parse_floor_faults(reply, {"id": "npc:1"}) == {field: code}
    assert field not in (A.parse_authored_profile(reply, "npc:1") or {})  # the floor itself is unchanged


def test_a_clean_reply_has_no_fault():
    assert A.parse_floor_faults(_with(), {"id": "npc:1"}) == {}


def test_the_reask_names_each_field_and_its_rule_and_keeps_the_rest():
    msg = A.field_reask_message({"secrets": "secrets-floor", "vocation": "roster-identity"}, {"vocation": "welder"})
    assert "- secrets:" in msg and str(A._HIDDEN_ENTRY_MIN_CHARS) in msg
    assert "- vocation:" in msg and "(welder)" in msg
    assert "keep every other field as it was" in msg


# -- the loop: re-asked until right -----------------------------------------------------------------------------------------------------

def test_a_partial_look_is_reasked_and_the_whole_facet_is_written():  # AU12 (it was dropped with no log)
    partial = _with(physicalCharacteristics={k: v for k, v in PHYS.items() if k != "hair"})
    n, sent, writes = _author([partial, _with()])
    assert n == 1 and len(sent) == 2
    assert "- physicalCharacteristics:" in sent[1][-1]["content"]
    assert sent[1][-2]["role"] == "assistant"  # the draft rides along so the re-ask fixes it
    assert writes[0]["physicalCharacteristics"]["hair"] == PHYS["hair"]
    assert _listed() == []


def test_secrets_under_the_floor_are_reasked_until_right():  # AU13
    n, sent, writes = _author([_with(secrets=["shy"]), _with(secrets=["shy"]), _with()])
    assert n == 1 and len(sent) == 3
    assert writes[0]["secrets"] == GOOD["secrets"]
    assert _listed() == []


def test_a_rename_is_reasked_and_leaving_the_name_out_is_right():  # AU16
    npc = {"id": "npc:1", "name": "Rostered Name"}
    n, sent, writes = _author([_with(name="Other Person"), _with()], npc=npc)
    assert n == 1 and len(sent) == 2 and "name" not in writes[0]
    assert _listed() == []


def test_still_floored_the_substitute_stands_and_the_card_is_listed():  # AU13, at the cap of the inline phase
    n, sent, writes = _author([_with(weakness="pride")])
    assert n == 1 and len(sent) == 1 + INLINE
    assert "weakness" not in writes[0]  # the seeded weakness stands in
    assert _listed() == [(A.AUTHORING_FIELDS_KIND, "npc:1")]
    assert A._FIELD_FAULTS[(A._skey(USER), "npc:1")] == ["weakness-floor"]


def test_a_reask_that_brings_a_new_look_problem_is_not_adopted():  # no check loosened
    partial = _with(physicalCharacteristics={k: v for k, v in PHYS.items() if k != "hair"})
    gray = _with(physicalCharacteristics=dict(PHYS, hair="a silver-gray crop"))
    n, sent, writes = _author([partial, gray], npc={"id": "npc:1", "age": 24})
    assert len(sent) == 1 + INLINE  # every re-ask brought gray hair on a 24-year-old: none adopted
    assert all("silver" not in json.dumps(w) for w in writes)
    assert _listed() == [(A.AUTHORING_FIELDS_KIND, "npc:1")]


def test_nothing_writable_asks_for_the_whole_dossier_again():  # AU18
    npc = {"id": "npc:1", "name": "Rostered Name"}
    only_name = json.dumps({"name": "Other Person"})
    n, sent, writes = _author([only_name, _with()], npc=npc)
    assert n == 1 and len(sent) == 2 and writes[0]["biography"] == BIO
    assert sent[1][-2]["role"] != "assistant"  # a fresh dossier, not a fix of an empty one


def test_nothing_writable_still_failing_leaves_the_card_unwritten_and_listed():  # AU18
    npc = {"id": "npc:1", "name": "Rostered Name"}
    n, sent, writes = _author([json.dumps({"name": "Other Person"})], npc=npc)
    assert n == 0 and writes == [] and len(sent) == 1 + INLINE
    assert _listed() == [(G.UNAUTHORED_KIND, "npc:1")]


def test_a_biography_missing_with_the_gate_off_is_listed(monkeypatch):  # AU25
    monkeypatch.setenv("ORWELL_CAST_GATE", "0")
    n, _sent, writes = _author([_with(biography=None)])
    assert n == 0 and writes == []
    assert (G.UNAUTHORED_KIND, "npc:1") in _listed()


def test_a_clean_rerun_closes_the_listed_item():
    _author([_with(weakness="pride")])
    assert _listed() == [(A.AUTHORING_FIELDS_KIND, "npc:1")]
    A._attempt_ledger.clear()
    _author([_with()])
    assert _listed() == [] and (A._skey(USER), "npc:1") not in A._FIELD_FAULTS


# -- the retry-list handler ------------------------------------------------------------------------------------------------------------

def _handler_env(monkeypatch, started=True, still=False):
    from src import orwell_engine
    calls = []

    async def gs(user=None):
        return {"started": started}

    async def backfill(ids, owner):
        calls.append((list(ids), owner, A._attempt_ledger.get(A._safe_user(owner), {}).get("npc:1")))
        if still:
            A._FIELD_FAULTS[(A._skey(owner), "npc:1")] = ["weakness-floor"]
        else:
            A._FIELD_FAULTS.pop((A._skey(owner), "npc:1"), None)
        return 1
    monkeypatch.setattr(orwell_engine, "get_game_state", gs)
    monkeypatch.setattr(A, "backfill_unauthored", backfill)
    return calls


def test_the_handler_is_registered_and_its_module_is_imported_by_the_worker():
    assert RP._HANDLERS.get(A.AUTHORING_FIELDS_KIND) is A._redo_authoring_fields
    assert "src.orwell_cast_authoring" in RP.HANDLER_MODULES


def test_the_handler_reauthors_with_a_fresh_ledger_and_passes_when_right(monkeypatch):
    calls = _handler_env(monkeypatch)
    A._attempt_ledger.setdefault(A._safe_user(USER), {})["npc:1"] = A._ATTEMPT_CAP
    asyncio.run(A._redo_authoring_fields(USER, "npc:1", {"codes": ["weakness-floor"]}))
    assert calls == [(["npc:1"], USER, None)]


def test_the_handler_fails_while_a_field_is_still_floored(monkeypatch):
    _handler_env(monkeypatch, still=True)
    with pytest.raises(RP.RetryFailure):
        asyncio.run(A._redo_authoring_fields(USER, "npc:1", {}))


def test_the_handler_drops_the_item_when_no_game_runs(monkeypatch):
    _handler_env(monkeypatch, started=False)
    with pytest.raises(RP.Obsolete):
        asyncio.run(A._redo_authoring_fields(USER, "npc:1", {}))


def test_the_listed_payload_is_codes_only():
    _author([_with(weakness="pride")])
    item = next(iter(RP._load().values()))
    assert item["payload"] == {"codes": ["weakness-floor"]}

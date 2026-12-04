"""ORW-1457 (prod 2026-12-04 02:16:32Z): the fit audit planned 6 look rewrites and 2 "carried nothing usable": the card only lacked a lookSignature,
the reply carried a wardrobe (thrown away, it was not asked for) and a hair signature (thrown away, hair was full). The recorded reply shape:
keys lookSignature + wardrobe, 3 wardrobe pieces, signature kind hair."""
import json

from conftest import _run  # noqa: E402
from src import orwell_cast_authoring as ca

_PC = {"heightBuild": "tall and lean", "skinTone": "tan", "hair": "short brown hair, cropped close", "facialFeatures": "a square jaw",
       "distinguishingMark": "none notable", "ageLook": "youthful", "style": "a plain grey sweatshirt and jeans",
       "wardrobe": ["grey crewneck sweatshirt", "dark straight-leg jeans", "white canvas sneakers"],
       "onCamera": "arms folded, eyes on the camera, a small wry smile."}


def _card(i, sig):
    pc = dict(_PC)
    if sig:
        pc["lookSignature"] = sig
    return {"id": f"npc:{i}", "age": 30, "presentation": "everyday casual", "vocation": "office manager", "physicalCharacteristics": pc}


def _cast():
    # two hair signatures already: hair is full (cap 2); npc:3 has no signature
    return [_card(1, "a close buzz cut kept short"), _card(2, "short hair cropped close at the sides"), _card(3, None)]


def _run_audit(replies):
    asks, writes = [], {}

    async def llm_fn(messages):
        asks.append(messages[-1]["content"] if messages else "")
        return replies.pop(0) if replies else json.dumps({"misfits": []})

    async def write_look_fn(hid, new):
        writes[hid] = new
        return {"accepted": True}

    done = _run(ca.fit_audit_pass(_cast(), llm_fn, write_look_fn))
    return done, writes, asks


def test_a_missing_signature_is_asked_alone_and_names_the_full_kinds():
    reply = json.dumps({"lookSignature": "a thin silver chain necklace worn every day"})
    done, writes, asks = _run_audit([json.dumps({"misfits": []}), reply])
    ask = asks[1].split("A casting director", 1)[1]  # the instruction, not the card facts
    assert "Keep the wardrobe as it is" in ask and '{"lookSignature": "..."}' in ask and '"wardrobe"' not in ask
    assert "already taken by other cards" in ask and "hair" in ask.split("already taken by other cards")[1]
    assert done == 1 and writes["npc:3"] == {"lookSignature": "a thin silver chain necklace worn every day"}


def test_the_prod_reply_shape_gets_one_re_ask_naming_the_full_kind_instead_of_nothing_usable():
    prod_shape = json.dumps({"wardrobe": ["navy work jacket", "grey tee", "dark jeans"], "lookSignature": "hair cropped close and kept neat"})
    fixed = json.dumps({"lookSignature": "a thin silver chain necklace worn every day"})
    done, writes, asks = _run_audit([json.dumps({"misfits": []}), prod_shape, fixed])
    assert "which other cards already have" in asks[2]
    assert done == 1 and writes["npc:3"] == {"lookSignature": "a thin silver chain necklace worn every day"}  # the clothes stand


def test_a_re_ask_that_still_picks_a_full_kind_leaves_the_card_as_it_was():
    still_hair = json.dumps({"lookSignature": "a short buzz cut"})
    done, writes, asks = _run_audit([json.dumps({"misfits": []}), still_hair, still_hair])
    assert done == 0 and "npc:3" not in writes and len(asks) == 3  # bounded: one ask, one re-ask


def test_a_refused_rewrite_logs_the_exact_rule():
    lines = []
    lid = ca.logger.add(lambda m: lines.append(str(m)), level="INFO")
    try:
        still_hair = json.dumps({"wardrobe": ["navy work jacket", "grey tee", "dark jeans"], "lookSignature": "a short buzz cut"})
        _run_audit([json.dumps({"misfits": []}), still_hair, still_hair])
    finally:
        ca.logger.remove(lid)
    hit = [ln for ln in lines if "carried nothing usable" in ln]
    assert hit and "refused-by=wardrobe-not-asked+signature-kind-full:hair" in hit[0], hit

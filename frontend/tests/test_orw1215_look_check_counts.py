"""ORW-1215: the cast-authoring summary line reports how many first drafts failed a look check and how many looks fell back to the seeded brief, so a bad run is one line, not 24 scattered ones. Roles only."""
import json
import re

from conftest import _run  # noqa: E402
from src import orwell_cast_authoring as ca

_NPC = {"biography": "A seeded floor biography that the engine keeps when the writer omits its own.", "id": "npc:1", "age": 22, "presentation": "western ranch",
        "physicalCharacteristics": {"hair": "short brown hair", "heightBuild": "tall and lean", "style": "x", "distinguishingMark": "none notable"}}


def _profile(**kw):
    pc = {"heightBuild": "tall and lean", "skinTone": "tan", "hair": "short brown hair", "facialFeatures": "a square jaw", "distinguishingMark": "none notable",
          "ageLook": "youthful", "style": "a pearl-snap shirt and boots", "wardrobe": ["pearl-snap shirt", "worn boots"], "onCamera": "leans in with a half smile; at the kitchen counter."}
    pc.update(kw)
    return json.dumps({"biography": "A blunt rancher from Texas who came up the hard way. Friends call him loyal.", "vocation": "rancher", "physicalCharacteristics": pc})


def _summary(replies):
    lines, n = [], [0]

    async def llm_fn(messages):
        n[0] += 1
        return replies[min(n[0] - 1, len(replies) - 1)]

    async def write_fn(p):
        return {"accepted": True}

    lid = ca.logger.add(lambda m: lines.append(str(m)), level="INFO")
    try:
        _run(ca.author_cast([dict(_NPC)], llm_fn, write_fn))
    finally:
        ca.logger.remove(lid)
    hit = [ln for ln in lines if "cast authoring: authored" in ln]
    assert hit, lines
    m = re.search(r"look checks: (\d+) failed first draft\(s\), (\d+) fell back", hit[0])
    assert m, hit[0]
    return int(m.group(1)), int(m.group(2))


def test_a_clean_card_counts_zero():
    assert _summary([_profile()]) == (0, 0)


def test_a_failed_first_draft_fixed_by_the_retry_counts_one_failure_no_fallback():
    assert _summary([_profile(hair="silver-streaked undercut"), _profile()]) == (1, 0)


def test_a_failed_retry_counts_a_failure_and_a_fallback():
    bad = _profile(hair="silver hair", wardrobe=["Def Leppard tee", "boots"], onCamera="kitchen and also the backyard")
    assert _summary([bad]) == (1, 1)


def test_a_repair_that_clears_every_problem_records_no_fallback(monkeypatch):
    """Kevin 12-04 (prod 02:15Z): the strict retry failed, the targeted repair fixed the one failing field, and the card still
    counted a fallback, logged "fell back ... after the retry ()" and recorded a look-fallback soft-fail. Nothing fell back."""
    from src import log_rings
    soft = []
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda code, *a, **k: soft.append(code))
    bad = _profile(onCamera="kitchen and also the backyard")
    fix = json.dumps({"onCamera": "leans in with a half smile; at the kitchen counter."})
    lines = []
    lid = ca.logger.add(lambda m: lines.append(str(m)), level="INFO")
    try:
        assert _summary([bad, bad, fix]) == (1, 0)
    finally:
        ca.logger.remove(lid)
    assert "cast-authoring:look-fallback" not in soft, soft
    assert "cast-authoring:look-check-failed" in soft, soft

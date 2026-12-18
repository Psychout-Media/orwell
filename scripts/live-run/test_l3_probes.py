"""ORW-795 (alliance yes probe) and ORW-796 (eviction leg) in the L3 driver and read. Offline, no rig, no model. Run: python3 -m pytest scripts/live-run/test_l3_probes.py"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import l3_read as l3  # noqa: E402
from live_week import alliance_turn, alliance_result, PITCH_WAIT_TURNS, ABRASIVE  # noqa: E402
from test_l3_read import season  # noqa: E402


def _turns(tmp, orw795=None, kinds=(), name="turns.jsonl"):
    rows = [{"label": "w1-1", "text": "Quiet."}]
    if orw795:
        rows.append({"label": "w2-4", "probe": "orw795-pitch", "orw795": orw795})
    rows += [{"label": "w5-%d-card" % i, "card_kind": k} for i, k in enumerate(kinds)]
    p = tmp / name
    p.write_text("\n".join(json.dumps(r) for r in rows))
    return p


def test_the_driver_says_yes_to_a_live_pitch_and_proposes_after_the_wait():
    text, route, pid = alliance_turn([{"id": "al1", "name": "The Six"}], 1)
    assert route == "pitch" and pid == "al1" and "The Six" in text
    assert alliance_turn([], PITCH_WAIT_TURNS - 1) is None
    assert alliance_turn(None, PITCH_WAIT_TURNS)[1:] == ("propose", None)


def test_the_alliance_result_reads_the_players_own_list():
    assert alliance_result("pitch", "al1", [], [{"id": "al1"}], True) == {"route": "pitch", "pitch_staged": True, "yes_spoken": True, "in_list": True}
    assert alliance_result("pitch", "al1", [], [{"id": "x"}], True)["in_list"] is False
    assert alliance_result("propose", None, ["old"], [{"id": "old"}, {"id": "new"}], True)["in_list"] is True
    assert alliance_result("propose", None, ["old"], [{"id": "old"}], False) == {"route": "propose", "pitch_staged": False, "yes_spoken": False, "in_list": False}


def test_the_read_prints_the_alliance_line_with_turn_ids(tmp_path):
    p = _turns(tmp_path, {"route": "pitch", "pitch_staged": True, "yes_spoken": True, "in_list": False})
    ap = l3.alliance_probe(str(p))
    assert ap["line"] == "ORW-795: pitch staged y, yes spoken y, player in alliance list n" and ap["turn_ids"] == ["w2-4", 2]
    assert not l3.alliance_probe(str(_turns(tmp_path, name="none.jsonl")))["found"] and not l3.alliance_probe(None)["found"]
    out = tmp_path / "out"
    l3.main(["--fe-data", str(season(tmp_path)), "--turns", str(p), "--out", str(out)])
    rep = json.loads((out / "l3-report.json").read_text())
    assert any(h["card"] == "ORW-795" and "player in alliance list n" in h["text"] for h in rep["handChecks"])


def test_the_eviction_leg_counts_cards_and_flags_a_double_advance(tmp_path):
    rows = [{"turnId": "a", "toolsCalled": ["advanceGame"], "beatSeqBefore": 4, "beatSeqAfter": 5},
            {"turnId": "b", "toolsCalled": ["advanceGame", "advanceGame"], "beatSeqBefore": 5, "beatSeqAfter": 7},
            {"turnId": "c", "toolsCalled": [], "beatSeqBefore": 9, "beatSeqAfter": 8}]
    assert l3.double_advance(rows) == ["b", "c"]
    el = l3.eviction_leg(str(_turns(tmp_path, kinds=["exit-interview", "spectator-choice", "spectator-choice"])), rows[:1])
    assert el["cards"] == {"exit-interview": 1, "spectator-choice": 2} and el["evicted"] and el["ok"]
    assert not l3.eviction_leg(str(_turns(tmp_path, kinds=["exit-interview"], name="b.jsonl")), [])["ok"]  # an exit card with no spectator-choice card is a LOOK
    out = tmp_path / "out2"
    l3.main(["--fe-data", str(season(tmp_path)), "--turns", str(_turns(tmp_path, name="c.jsonl")), "--eviction-leg", "--out", str(out)])
    assert "evicted n" in (out / "l3-report.md").read_text()


def test_the_abrasive_lines_are_plain_chat():
    assert len(ABRASIVE) >= 3 and all(isinstance(x, str) and x.startswith("I ") for x in ABRASIVE)

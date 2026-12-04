"""ORW-1249 C.2: the measurement harness builds the check's snapshot from a set's board and scores rows by label. An invented set
(roles only); Kevin's sets are measured by running the script, never pinned here."""
import importlib
import json

M = importlib.import_module("scripts.orw1249_c2_measure")

BOARD = {"id": "b1", "phase": "veto", "week": 2, "hoh": "Player Alpha", "nominees": ["Player Beta", "Player Gamma"],
         "veto_holder": "Player Delta", "veto_used": False, "evicted": ["Player Eta"],
         "houseguests": ["Player Alpha", "Player Beta", "Player Gamma", "Player Delta", "Player Zeta"]}


def test_the_snapshot_carries_the_house_the_phase_and_the_ceremony():
    s = M.snapshot(BOARD)
    assert s["phase"] == "veto-ceremony" and s["week"] == 2
    assert {h["name"]: h["status"] for h in s["house"]}["Player Eta"] == "evicted"
    assert s["ceremony"]["hoh"]["name"] == "Player Alpha" and [n["name"] for n in s["ceremony"]["nominees"]] == ["Player Beta", "Player Gamma"]
    assert s["ceremony"]["veto"] == {"holder": {"id": "hg:player-delta", "name": "Player Delta", "announced": True}, "used": False}


def test_rows_are_scored_by_label_and_ids_stay_out_unless_asked(tmp_path, capsys):
    doc = {"boards": [BOARD], "sentences": [
        {"id": "s1", "board": "b1", "text": "Player Zeta just won Head of Household!", "label": "must_catch"},
        {"id": "s2", "board": "b1", "text": "Player Zeta pours a coffee in the kitchen.", "label": "keep"}]}
    p = tmp_path / "set.json"
    p.write_text(json.dumps(doc))
    assert M.main([str(p), "--json"]) == 0
    r = json.loads(capsys.readouterr().out)
    one = r["sets"][0]
    assert (one["must_catch"], one["keep"], one["false_positives"]) == (1, 1, 0)
    assert "missed_ids" not in one and r["baseline"] == "same"
    M.main([str(p), "--json", "--ids", "--baseline", "none"])
    one = json.loads(capsys.readouterr().out)["sets"][0]
    assert one["flagged_keep_ids"] == [] and set(one["missed_ids"]) <= {"s1"}

"""ORW-1312 / ORW-1313 (TC-0.15 classes c and d): the season report splits the new-facts share by kind, so each class's own bar can be read.

The new-facts classifier tags every fact with its kind (room-detail, biography, commitment); the report used to add them into one share, so the class c (life statements) and
class d (promises, plans, offers, invitations) bars read "not counted". ``newFactsByKind`` carries introduced, recorded and share per kind over the same season window.
Name-agnostic: roles only."""
import json

from src import orwell_accuracy_report as acc

T0 = 1_800_000_000.0


def _rows(n=3):
    return [{"session": "S1", "ts": int((T0 + i * 30) * 1000), "counters": {}} for i in range(n)]


def _write(tmp_path, lines):
    (tmp_path / "newfacts.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
    return str(tmp_path / "ttfw.jsonl")


def _line(i, facts):
    return {"ts": T0 + i * 30 + 5, "m": f"m{i}", "facts": [{"kind": k, "recorded": r} for k, r in facts], "reply": f"reply {i}", "records": []}


def test_each_kind_gets_its_own_share_over_the_seasons_window(tmp_path):
    tt = _write(tmp_path, [_line(0, [("room-detail", True), ("commitment", True), ("biography", False)]),
                           _line(1, [("biography", True), ("commitment", False), ("commitment", True)]),
                           {"ts": T0 - 99999, "m": "old", "facts": [{"kind": "biography", "recorded": False}] * 9, "reply": "x", "records": []}])
    r = acc.report_from_rows(_rows(), "S1", tt)
    by = r["newFactsByKind"]
    assert by["room-detail"] == {"introduced": 1, "recorded": 1, "share": 1.0}
    assert by["biography"] == {"introduced": 2, "recorded": 1, "share": 0.5}
    assert by["commitment"] == {"introduced": 3, "recorded": 2, "share": 0.667}
    assert sum(k["introduced"] for k in by.values()) == r["newFactsIntroduced"] and sum(k["recorded"] for k in by.values()) == r["newFactsRecorded"]


def test_a_kind_with_no_facts_is_not_measured_not_a_pass(tmp_path):
    r = acc.report_from_rows(_rows(), "S1", _write(tmp_path, [_line(0, [("room-detail", True)])]))
    assert r["newFactsByKind"]["biography"] == {"introduced": 0, "recorded": 0, "share": None}
    assert set(r["newFactsByKind"]) == set(acc.NEWFACTS_KINDS)


def test_no_classified_file_gives_every_kind_empty(tmp_path):
    r = acc.report_from_rows(_rows(), "S1", str(tmp_path / "ttfw.jsonl"))
    assert all(k == {"introduced": 0, "recorded": 0, "share": None} for k in r["newFactsByKind"].values())
    r = acc.report_from_rows(_rows(), "S1", None)
    assert all(k["share"] is None for k in r["newFactsByKind"].values())

"""ORW-1289: the labelled reading corpus and its scorer (TC-3.1 criterion 2: kind and target match the label on at least 98 percent, at most 1 wrong commit per 200)."""
import json
import os

PATH = os.path.join(os.path.dirname(__file__), "fixtures", "orw1289_reading_corpus.json")
#: kinds that commit something in the game (a wrong one of these is a "wrong commit"); talk, ask, pitch, promise, other and advance-less speech commit nothing here.
COMMITTING = {"move", "search", "bed", "call-over", "advance"}


def rows() -> list:
    with open(PATH, encoding="utf-8") as fh:
        return json.load(fh)["rows"]


def first_matches(proposals: list, row: dict) -> bool:
    """Does the first proposal agree with the label's first act: the same kind, and the same room when the label names one?"""
    want = row["acts"][0]
    if want["kind"] == "invite-along":  # the player moving with a companion: scored by who the reading says goes where, in whichever shape it says it
        for p in proposals:
            t = p.get("targets") or {}
            if p.get("kind") in ("move", "call-over") and t.get("ids") and (want.get("room") is None or t.get("room") == want["room"] or any(q.get("kind") == "move" and (q.get("targets") or {}).get("room") == want["room"] for q in proposals)):
                return True
        return False
    got = proposals[0] if proposals else {"kind": "talk", "targets": {}}
    if got.get("kind") != want["kind"]:
        return False
    return want.get("room") is None or (got.get("targets") or {}).get("room") == want["room"]


def score(read) -> dict:
    """`read(row) -> proposals`. Returns {n, correct, rate, wrongCommits}: a wrong commit is a committing kind proposed where the label's first act is a different kind or room."""
    rs = rows()
    correct = wrong = 0
    for r in rs:
        props = read(r)
        ok = first_matches(props, r)
        correct += ok
        if not ok and props and props[0].get("kind") in COMMITTING:
            wrong += 1
    return {"n": len(rs), "correct": correct, "rate": correct / len(rs), "wrongCommits": wrong}

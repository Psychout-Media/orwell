"""ORW-1289: the labelled reading corpus and its scorer (TC-3.1 criterion 2: kind and target match the label on at least 98 percent, at most 1 wrong commit per 200)."""
import json
import os

PATH = os.path.join(os.path.dirname(__file__), "fixtures", "orw1289_reading_corpus.json")
#: kinds that commit something in the game (a wrong one of these is a "wrong commit"); talk, ask, pitch, promise, other and advance-less speech commit nothing here.
HERE = "living-room"  # where the runner says the player is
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
    if want["kind"] == "move" and want.get("room") == (row.get("here") or HERE) and got.get("kind") != "move":  # a walk into the room the player is already in changes nothing: the next act may lead
        return got.get("kind") == (row["acts"][1]["kind"] if len(row["acts"]) > 1 else "talk")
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


def _wait_right(want: dict, got: dict) -> bool:
    """Does the typed wait say what the message says? Only what the label states is compared."""
    if "minutes" in want and got.get("minutes") != want["minutes"]:
        return False
    if "clock" in want and got.get("clock") != want["clock"]:
        return False
    return not want.get("untilEvent") or bool(got.get("untilEvent") or got.get("event"))


def field_scores(rows: list, proposals: list, *, here: str = "living-room") -> dict:
    """ORW-1521: the fields beside the first act that the engine acts on. `proposals[i]` is the reading of `rows[i]`. Row numbers only, never text.
    `commits` = rows where the reading would change the game on its own: an invented wait, a wait of the wrong length, or a call-over sent to a room nobody named."""
    wait = {"labelled": 0, "right": 0, "missed": [], "wrong": [], "invented": []}
    private = {"labelled": 0, "right": 0, "missed": [], "invented": []}
    rooms: list = []
    for i, (row, props) in enumerate(zip(rows, proposals)):
        want, got = row.get("wait"), next((p["wait"] for p in props if isinstance(p.get("wait"), dict)), None)
        if isinstance(want, dict):
            wait["labelled"] += 1
            if got is None:
                wait["missed"].append(i)
            elif _wait_right(want, got):
                wait["right"] += 1
            else:
                wait["wrong"].append(i)
        elif want is None and got is not None:
            wait["invented"].append(i)
        asked, said = row.get("private"), any(p.get("private") for p in props)
        if asked is True:
            private["labelled"] += 1
            private["right"] += said
            if not said:
                private["missed"].append(i)
        elif asked is None and said:
            private["invented"].append(i)
        first = row["acts"][0]
        if first["kind"] == "call-over" and not first.get("room") and any(p.get("kind") == "call-over" and (p.get("targets") or {}).get("room") not in (None, row.get("here") or here) for p in props):
            rooms.append(i)
    return {"wait": wait, "private": private, "callRoomInvented": rooms, "commits": sorted({*wait["invented"], *wait["wrong"], *rooms})}

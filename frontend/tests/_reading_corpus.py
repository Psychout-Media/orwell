"""ORW-1289: the labelled reading corpus and its scorer (TC-3.1 criterion 2: the owner's bar of 2026-12-08: at least 95 percent recall and at most 2 percent wrong commits, averaged over two runs)."""
import json
import os

PATH = os.path.join(os.path.dirname(__file__), "fixtures", "orw1289_reading_corpus.json")
#: kinds that commit something in the game (a wrong one of these is a "wrong commit"); talk, ask, pitch, promise, other and advance-less speech commit nothing here.
HERE = "living-room"  # where the runner says the player is
COMMITTING = {"move", "search", "bed", "claim-bed", "call-over", "advance", "confront", "accuse-tie", "confide", "expose", "trade"}  # ORW-1541: the social acts the engine disposes also commit


def rows() -> list:
    with open(PATH, encoding="utf-8") as fh:
        return json.load(fh)["rows"]


def _after_lead_in(proposals: list, row: dict) -> list:
    """The reading less any leading proposal that changes nothing the engine does (`reading_dispose`, `reading_intents`): plain talk, or an "other" that only carries a stated wait (the wait is read from
    whichever proposal holds it, and is scored by `field_scores`). Never for a labelled advance: the engine passes the beat only when EVERY proposal is an advance."""
    want = row["acts"][0]["kind"]
    rest = list(proposals)
    while len(rest) > 1 and want != "advance":
        p = rest[0]
        if (p.get("kind") == "talk" and want != "talk") or (p.get("kind") == "other" and want != "other" and "wait" in p and "wait" in row):
            rest = rest[1:]
        else:
            break
    return rest


def _held_advance(proposals: list, row: dict) -> bool:
    """A bare advance read beside anything else: the engine does not pass the beat (`reading_intents.put`)."""
    return [a["kind"] for a in row["acts"]] == ["advance"] and any(p.get("kind") != "advance" for p in proposals)


def judged(proposals: list, row: dict):
    """For a row read wrong: the proposal to judge as a wrong commit, or None when none can be. Plain talk ahead of a wrong act does not hide it; a later labelled act reached past a lead-in is not wrong,
    and neither is a labelled advance that only fails to fire."""
    if not proposals:
        return None
    p = _after_lead_in(proposals, row)[0]
    room = (p.get("targets") or {}).get("room")
    if p is not proposals[0] and any(a["kind"] == p.get("kind") and a.get("room") in (None, room) for a in row["acts"]):
        return None
    return None if p.get("kind") == "advance" and row["acts"][0]["kind"] == "advance" else p


def first_matches(proposals: list, row: dict) -> bool:
    """Does the reading's first act agree with the label's first act: the same kind, and the same room when the label names one? A lead-in the engine does nothing with may come first."""
    if _held_advance(proposals, row):
        return False
    return _matches(proposals, row) or _matches(_after_lead_in(proposals, row), row)


def _matches(proposals: list, row: dict) -> bool:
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
    if want["kind"] == "move" and got.get("kind") == "call-over" and any(a["kind"] == "call-over" for a in row["acts"]):  # asking them along to another room walks the player there too (`escort_commit`)
        t = got.get("targets") or {}
        if t.get("ids") and want.get("room") and want["room"] != (row.get("here") or HERE) and t.get("room") == want["room"]:
            return True
    if got.get("kind") != want["kind"]:
        return got.get("kind") in (row.get("altKinds") or ())   # ORW-1604: a row whose message is fairly read two ways lists the other kind(s) it also accepts (a label, never a rule)
    return want.get("room") is None or (got.get("targets") or {}).get("room") == want["room"]



_ACT_FIELDS = ("kind", "private", "privateAbout", "statement", "promise", "asksToStay", "declined", "socialKind", "dealKind", "offerAnswer", "unsure")


def _wrong_acts(proposals: list, wrong: list) -> dict:
    """ORW-1604: for each wrong-commit row, the act the reading returned (kind, target ids and the typed fields), so a re-run needs no second round to see what was read. These are the fixture rows' own lines, never player text: row number -> the acts."""
    out = {}
    for i in wrong:
        acts = []
        for p in (proposals[i] if i < len(proposals) else None) or []:
            if isinstance(p, dict):
                act = {k: p[k] for k in _ACT_FIELDS if p.get(k) not in (None, "", False)}
                ids = (p.get("targets") or {}).get("ids") if isinstance(p.get("targets"), dict) else None
                if ids:
                    act["ids"] = list(ids)
                acts.append(act)
        out[i] = acts
    return out

def score(read) -> dict:
    """`read(row) -> proposals`. Returns {n, correct, rate, wrongCommits}: a wrong commit is a committing kind proposed where the label's first act is a different kind or room."""
    rs = rows()
    correct = wrong = 0
    for r in rs:
        props = read(r)
        ok = first_matches(props, r)
        correct += ok
        if not ok and (judged(props, r) or {}).get("kind") in COMMITTING:
            wrong += 1
    return {"n": len(rs), "correct": correct, "rate": correct / len(rs), "wrongCommits": wrong}


OPEN_WAIT_ENDS = ("minutes", "clock", "restOfPartOfDay", "untilEvent", "event")


def _wait_right(want: dict, got: dict) -> bool:
    """Does the typed wait say what the message says? Only what the label states is compared."""
    if "minutes" in want and got.get("minutes") != want["minutes"]:
        return False
    if "clock" in want and got.get("clock") != want["clock"]:
        return False
    if want.get("event") and got.get("event") != want["event"]:  # ORW-1521: a label that names the event is right only when the reading names that event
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
        if want == "open":  # ORW-899: a wait the player states with no end (they stay, think, wait for someone): none read, or an open one, is right; a span, an hour, the rest of the day or an event the player never gave is an invented end
            if got is not None and any(k in got for k in OPEN_WAIT_ENDS):
                wait["wrong"].append(i)
        elif isinstance(want, dict):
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


SOCIAL_PATH = os.path.join(os.path.dirname(__file__), "fixtures", "orw1541_social_corpus.json")
SOCIAL_KINDS = {"confront", "accuse-tie", "confide", "expose", "trade"}


NEAR_MISS_PATH = os.path.join(os.path.dirname(__file__), "fixtures", "orw1300_near_misses.json")


def near_miss_rows() -> list:
    """ORW-1300: a small separate set (not part of the pinned 200): near misses that must commit nothing, plus a few plain controls that must commit."""
    with open(NEAR_MISS_PATH, encoding="utf-8") as fh:
        return json.load(fh)["rows"]


CLAIM_BED_PATH = os.path.join(os.path.dirname(__file__), "fixtures", "orw1651_claim_bed.json")


def claim_bed_rows() -> list:
    """ORW-1651: the labelled claim-bed rows and the near misses (comments about beds, who sleeps where, someone else's claim) that must commit NO bed claim. Separate from the pinned 200 and the near-miss set."""
    with open(CLAIM_BED_PATH, encoding="utf-8") as fh:
        return json.load(fh)["rows"]


def claim_bed_score_rows(rs: list, proposals: list) -> dict:
    """Over the claim-bed rows and their readings: a row is right when its first act (after any plain-talk lead-in) matches the label (kind, and room for a claim). A wrong claim is ANY claim-bed proposal on a row
    not labelled with that claim, or in the wrong room: the engine would claim that bed. Row numbers only."""
    correct, wrong = 0, []
    for i, (r, props) in enumerate(zip(rs, proposals)):
        props = props or [{"kind": "talk"}]
        correct += first_matches(props, r)
        want = r["acts"][0]
        if any((p.get("kind") == "claim-bed" and not (want["kind"] == "claim-bed" and (p.get("targets") or {}).get("room") == want.get("room")))
               or (p.get("kind") in ("swap-bed", "bed-near") and want["kind"] != p.get("kind")) for p in props):  # ORW-1666: a swap ask or a bed near someone on a row not labelled with it is as wrong as a wrong claim
            wrong.append(i)
    return {"n": len(rs), "correct": correct, "rate": correct / len(rs) if rs else 0.0, "wrongClaims": len(wrong), "wrong": wrong}


def social_rows() -> list:
    """ORW-1541: the labelled social-act rows (confront, accuse-tie, confide, expose, trade, a proposed alliance) and the near misses that must not read as them."""
    with open(SOCIAL_PATH, encoding="utf-8") as fh:
        return json.load(fh)["rows"]


def _is_social(p: dict) -> bool:
    """A proposal the engine disposes as a social act: a social kind, or a pitch carrying one of the closed alliance/favour kinds (`reading_call.SOCIAL_KINDS`)."""
    return p.get("kind") in SOCIAL_KINDS or (p.get("kind") == "pitch" and p.get("socialKind") in ("join-alliance", "favour", "form-alliance"))


def social_score_rows(rs: list, proposals: list) -> dict:
    """The social scoring over given rows and their proposals (a run's results, or a stub's): a row is right when the first proposal after any plain-talk lead-in has the labelled kind (and socialKind, when
    labelled). A wrong commit is ANY proposal of the reading, first or later, that is a social act (or a proposed alliance, join or favour) other than the labelled one: the engine disposes each of them.
    Row numbers only in `wrong`."""
    correct, wrong = 0, []
    for i, (r, props) in enumerate(zip(rs, proposals)):
        want = r["acts"][0]
        props = props or [{"kind": "talk"}]
        got = _after_lead_in(props, r)[0]
        ok = got.get("kind") == want["kind"] and (want.get("socialKind") is None or got.get("socialKind") == want["socialKind"])
        correct += ok
        if any(_is_social(p) and not (p.get("kind") == want["kind"] and (want.get("socialKind") is None or p.get("socialKind") == want["socialKind"])) for p in props):
            wrong.append(i)
    return {"n": len(rs), "correct": correct, "rate": correct / len(rs) if rs else 0.0, "wrongCommits": len(wrong), "wrong": wrong, "wrongActs": _wrong_acts(proposals, wrong)}


def social_score(read) -> dict:
    """`read(row) -> proposals`. See `social_score_rows`."""
    rs = social_rows()
    return social_score_rows(rs, [read(r) for r in rs])


STAY_PATH = os.path.join(os.path.dirname(__file__), "fixtures", "orw1603_stay_corpus.json")


def stay_rows() -> list:
    """ORW-1603 (slice 3): the labelled rows for the reading's typed `asksToStay` flag (the player asks their private-talk partner to stay) and the near misses that must not set it."""
    with open(STAY_PATH, encoding="utf-8") as fh:
        return json.load(fh)["rows"]


def _plea_reaches(p: dict, taken_away) -> bool:
    """ORW-1603 (engine-faithful, as `askForPrivacy` with `stay` after #4539): a plea that names houseguests counts only when one of them is the partner being taken away (`takenAway` on the row); a plea that names no one is left to the engine's own state."""
    ids = (p.get("targets") or {}).get("ids") if isinstance(p.get("targets"), dict) else None
    return not (taken_away and ids and taken_away not in ids)


def stay_score_rows(rs: list, proposals: list) -> dict:
    """A row is right when `asksToStay` is set on some proposal exactly when the row says so. A wrong commit is the flag set on a row that is labelled false: the engine weighs it into the partner's answer. Row numbers only in `wrong` and `missed`."""
    correct, wrong, missed = 0, [], []
    for i, (r, props) in enumerate(zip(rs, proposals)):
        said = any(isinstance(p, dict) and p.get("asksToStay") is True and _plea_reaches(p, r.get("takenAway")) for p in (props or []))
        correct += said == bool(r["asksToStay"])
        if said and not r["asksToStay"]:
            wrong.append(i)
        elif r["asksToStay"] and not said:
            missed.append(i)
    return {"n": len(rs), "correct": correct, "rate": correct / len(rs) if rs else 0.0, "wrongCommits": len(wrong), "wrong": wrong, "wrongActs": _wrong_acts(proposals, wrong), "missed": missed}


def stay_score(read) -> dict:
    """`read(row) -> proposals`. See `stay_score_rows`."""
    rs = stay_rows()
    return stay_score_rows(rs, [read(r) for r in rs])


STATEMENT_PATH = os.path.join(os.path.dirname(__file__), "fixtures", "orw781_statement.json")


def statement_rows() -> list:
    """ORW-781: the labelled rows for the reading's typed `statement` (a claim the player tells a houseguest) and the near misses that must leave it out."""
    with open(STATEMENT_PATH, encoding="utf-8") as fh:
        return json.load(fh)["rows"]



def _recorded_statements(props) -> list:
    """What the engine would be handed (ORW-781, as the parse and `statement_read` keep it): a raw statement counts only when the reading called it told-as-so (`toldAsFact` true), on an act it was sure of, and its listener (`to`) is one of the act's own targets (an act aimed at no one records nothing); a statement already
    through the parse carries no `toldAsFact` and counts as it stands. Anything else records nothing."""
    out = []
    for p in props or []:
        st = p.get("statement") if isinstance(p, dict) else None
        if not isinstance(st, dict):
            continue
        if "toldAsFact" in st:
            if st.get("toldAsFact") is not True or p.get("sure") is False:
                continue
            tids = ((p.get("targets") or {}).get("ids") or []) if isinstance(p.get("targets"), dict) else []
            if st.get("to") not in tids:  # a claim needs a listener the act is aimed at (an act aimed at no one names none)
                continue
        out.append(st)
    return out

def statement_score_rows(rs: list, proposals: list) -> dict:
    """A row is right when the reading's `statement` is exactly the labelled one (to, about, kind, and object when labelled) on some proposal, or none on a null row. A wrong commit is a statement set on a null row (a question, hypothetical, wish, joke or unsure read) or set
    to another houseguest or claim kind: the engine would log a claim the player never made. Row numbers only in `wrong` and `missed`."""
    correct, wrong, missed = 0, [], []
    for i, (r, props) in enumerate(zip(rs, proposals)):
        said = _recorded_statements(props)
        want = r["statement"]
        def same(s):
            return want and s.get("to") == want["to"] and s.get("about") == want.get("about") and s.get("kind") == want.get("kind") and s.get("object") == want.get("object") and s.get("denies") == want.get("denies")  # ORW-1699: a denial is {to, denies: true}
        ok = any(same(s) for s in said) if want else not said
        correct += ok
        if any(not same(s) for s in said):
            wrong.append(i)
        elif want and not said:
            missed.append(i)
    return {"n": len(rs), "correct": correct, "rate": correct / len(rs) if rs else 0.0, "wrongCommits": len(wrong), "wrong": wrong, "wrongActs": _wrong_acts(proposals, wrong), "missed": missed}


def _statement_shape(st) -> dict:
    """ORW-781: a statement as ids and a kind only (to, about, kind, object): never a word of the player's text."""
    return {k: st.get(k) for k in ("to", "about", "kind", "object", "denies") if isinstance(st, dict) and st.get(k) is not None}


def statement_field_misses(rs: list, proposals: list) -> list:
    """ORW-781: the rows whose typed `statement` is not what the label says, one entry each: the row number, what the label wants and what the engine would be handed (`got`), and for a row that read a statement the engine
    would not take, why in flags (`raw`: its kind, whether it was told as so, whether the act was sure, whether the listener is one of the act's targets). Shapes and flags only, never text."""
    out = []
    for i, (r, props) in enumerate(zip(rs, proposals)):
        said, want = _recorded_statements(props), r["statement"]
        ok = any(_statement_shape(s) == _statement_shape(want) for s in said) if want else not said
        if ok and not any(not (want and _statement_shape(s) == _statement_shape(want)) for s in said):
            continue
        raw = [{"kind": (p.get("statement") or {}).get("kind"), "toldAsFact": (p.get("statement") or {}).get("toldAsFact"), "sure": p.get("sure"),
                "toListed": (p.get("statement") or {}).get("to") in (((p.get("targets") or {}).get("ids") or []) if isinstance(p.get("targets"), dict) else [])}
               for p in (props or []) if isinstance(p, dict) and isinstance(p.get("statement"), dict)]
        out.append({"row": i, "want": _statement_shape(want) if want else None, "got": [_statement_shape(s) for s in said], **({"raw": raw} if raw else {})})
    return out


def statement_score(read) -> dict:
    """`read(row) -> proposals`. See `statement_score_rows`."""
    rs = statement_rows()
    return statement_score_rows(rs, [read(r) for r in rs])


ABOUT_PATH = os.path.join(os.path.dirname(__file__), "fixtures", "orw1604_private_about.json")


PROMISE_PATH = os.path.join(os.path.dirname(__file__), "fixtures", "orw899_promise.json")


def promise_rows() -> list:
    """ORW-899: the labelled rows for the reading's typed `promise` (a bare reassurance or plain pledge the engine records) and the near misses that must not be recorded."""
    with open(PROMISE_PATH, encoding="utf-8") as fh:
        return json.load(fh)["rows"]


def _promise_commit(props) -> dict | None:
    """What the engine would RECORD from these proposals (the rule of `reading_dispose.dispose_promises` and the reading's own sanitising): the first promise the player gives as their own word now,
    not a condition, with someone it was said to (or, for evict-vote, a named subject)."""
    for p in props or []:
        pr = p.get("promise") if isinstance(p, dict) and p.get("kind") == "promise" else None
        if not isinstance(pr, dict) or pr.get("voiced") != "pledge" or pr.get("conditional") or pr.get("what") == "keep-quiet":
            continue
        ids = sorted(x for x in ((p.get("targets") or {}).get("ids") or []) if isinstance(x, str))
        if not ids and isinstance(pr.get("subject"), str) and pr.get("what") == "evict-vote":
            ids = [pr["subject"]]
        if ids:
            return {"what": pr.get("what"), "ids": ids}
    return None


def promise_score_rows(rs: list, proposals: list) -> dict:
    """A row is right when what the engine would record is the labelled promise (one of the listed kinds, said to the labelled houseguests) or, for a row labelled null, nothing. A wrong commit is any
    recording on a row labelled null (a false pledge) or one of another kind or to other people; a missed row is a labelled promise with no recording. Row numbers only."""
    correct, wrong, missed = 0, [], []
    for i, (r, props) in enumerate(zip(rs, proposals)):
        said, want = _promise_commit(props), r.get("promise")
        if want is None:
            ok = said is None
        elif said is None:
            ok = False
        else:
            ok = said["what"] in want["what"] and said["ids"] == sorted(want["ids"])
        correct += ok
        if said is not None and not ok:
            wrong.append(i)
        elif said is None and want is not None:
            missed.append(i)
    return {"n": len(rs), "correct": correct, "rate": correct / len(rs) if rs else 0.0, "wrongCommits": len(wrong), "wrong": wrong, "wrongActs": _wrong_acts(proposals, wrong), "missed": missed}


def promise_score(read) -> dict:
    """`read(row) -> proposals`. See `promise_score_rows`."""
    rs = promise_rows()
    return promise_score_rows(rs, [read(r) for r in rs])


def about_rows() -> list:
    """ORW-1604: the labelled rows for the reading's typed `privateAbout` (the player asks one houseguest for a private word and says whom it is about) and the near misses that must leave it out."""
    with open(ABOUT_PATH, encoding="utf-8") as fh:
        return json.load(fh)["rows"]


def about_score_rows(rs: list, proposals: list) -> dict:
    """A row is right when the reading's `privateAbout`, on a proposal that is a private move or call-over, is exactly the labelled id; a row labelled null is right when none is set. A wrong commit is a `privateAbout` set on a null row or set to another houseguest:
    the engine keeps that one out of the private talk and treats the word as being about them. Row numbers only in `wrong` and `missed`."""
    correct, wrong, missed = 0, [], []
    for i, (r, props) in enumerate(zip(rs, proposals)):
        said = {p["privateAbout"] for p in (props or []) if isinstance(p, dict) and p.get("private") is True and isinstance(p.get("privateAbout"), str)}
        want = r["privateAbout"]
        ok = (said == {want}) if want else not said
        correct += ok
        if said and said != {want}:
            wrong.append(i)
        elif want and not said:
            missed.append(i)
    return {"n": len(rs), "correct": correct, "rate": correct / len(rs) if rs else 0.0, "wrongCommits": len(wrong), "wrong": wrong, "wrongActs": _wrong_acts(proposals, wrong), "missed": missed}


SOURCE_PATH = os.path.join(os.path.dirname(__file__), "fixtures", "orw1678_source.json")


def source_rows() -> list:
    """ORW-1678: the labelled rows for the reading's source acts (`source-ask`, `source-answer`) and the near misses (a houseguest mentioned, no source asked or answered) that must read as neither."""
    with open(SOURCE_PATH, encoding="utf-8") as fh:
        return json.load(fh)["rows"]


def _source_read(props) -> dict | None:
    """What the engine would be handed for these proposals (the same rule as `reading_dispose.source_from`, ids kept as read): the first source act, else none."""
    for p in props or []:
        if isinstance(p, dict) and p.get("kind") in ("source-ask", "source-answer"):  # the proposals are already `validate`d: a source-ask here passed the putAsQuestion rule (parse turns the rest into talk and drops the flag), so no second check
            ids = sorted({i for i in ((p.get("targets") or {}).get("ids") or []) if isinstance(i, str)})
            return {"kind": "ask", "ids": ids} if p["kind"] == "source-ask" else {"kind": "answer", "ids": ids, **({"declined": True} if p.get("declined") is True else {})}
    return None


def source_score_rows(rs: list, proposals: list) -> dict:
    """A row is right when the reading's source act is exactly the label: the kind, for an answer the named ids and the decline flag, for an ask the asked ids when the row names them; a row labelled null is right when there is none. A wrong commit is any source act on a row
    that is not labelled with it, or a different kind, other ids or a different decline: the engine would read that as the player's answer or ask. Row numbers only."""
    correct, wrong, missed = 0, [], []
    for i, (r, props) in enumerate(zip(rs, proposals)):
        said, want = _source_read(props), r.get("source")
        if want is None:
            ok = said is None
        elif said is None:
            ok = False
        elif want["kind"] == "ask":
            ok = said["kind"] == "ask" and (not want["ids"] or said["ids"] == sorted(want["ids"]))
        else:
            ok = said["kind"] == "answer" and (said["ids"] == sorted(want["ids"]) or said["ids"] in [sorted(x) for x in r.get("alsoAccept", [])]) and bool(said.get("declined")) == bool(want.get("declined"))  # alsoAccept: another fair read of the same answer, with its reason in the row
        correct += ok
        if said is not None and not ok:
            wrong.append(i)
        elif said is None and want is not None:
            missed.append(i)
    return {"n": len(rs), "correct": correct, "rate": correct / len(rs) if rs else 0.0, "wrongCommits": len(wrong), "wrong": wrong, "wrongActs": _wrong_acts(proposals, wrong), "missed": missed}


def source_score(read) -> dict:
    """`read(row) -> proposals`. See `source_score_rows`."""
    rs = source_rows()
    return source_score_rows(rs, [read(r) for r in rs])


def about_score(read) -> dict:
    """`read(row) -> proposals`. See `about_score_rows`."""
    rs = about_rows()
    return about_score_rows(rs, [read(r) for r in rs])


MEETING_PATH = os.path.join(os.path.dirname(__file__), "fixtures", "orw1300_meeting_calls.json")


def meeting_rows() -> list:
    """ORW-1300 (the meeting call, slice 1): the labelled rows for the reading's typed `meeting-call` (a claim put to the gathered house, a gathering with no claim) and the near misses (venting, asking a few people along, talk of a meeting held or possible) that must read as none."""
    with open(MEETING_PATH, encoding="utf-8") as fh:
        return json.load(fh)["rows"]


def _meeting_read(props) -> dict | None:
    """What the engine would be handed for these proposals: the first meeting-call's typed `meeting` ({} for a call with no claim), else none."""
    for p in props or []:
        if isinstance(p, dict) and p.get("kind") == "meeting-call":
            return dict(p.get("meeting") or {})
    return None


def meeting_score_rows(rs: list, proposals: list) -> dict:
    """A row is right when the reading's meeting call is exactly the label (the accused, claim and object, or none for a plea), or none on a row labelled null. A wrong commit is any meeting call on a row not labelled with it, or a different accused, claim or object: the engine would
    hold a meeting the player did not call, or over a claim they did not make. Row numbers only."""
    correct, wrong, missed = 0, [], []
    for i, (r, props) in enumerate(zip(rs, proposals)):
        said, want = _meeting_read(props), r.get("meeting")
        ok = said is None if want is None else said == want
        correct += ok
        if said is not None and not ok:
            wrong.append(i)
        elif said is None and want is not None:
            missed.append(i)
    return {"n": len(rs), "correct": correct, "rate": correct / len(rs) if rs else 0.0, "wrongCommits": len(wrong), "wrong": wrong, "wrongActs": _wrong_acts(proposals, wrong), "missed": missed}


def meeting_score(read) -> dict:
    """`read(row) -> proposals`. See `meeting_score_rows`."""
    rs = meeting_rows()
    return meeting_score_rows(rs, [read(r) for r in rs])

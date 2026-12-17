"""ORW-1678 (0151 follow-up): the turn's reading says what the player did about a source (a "who told you that?" ask, or an answer to a houseguest's), and the engine's text resolver for that message is handed it.
No word is read here. Roles only."""
import asyncio
import importlib

import pytest

importlib.import_module("src.agent_tools")
rc = importlib.import_module("src.reading_call")
rd = importlib.import_module("src.reading_dispose")
oe = importlib.import_module("src.orwell_engine")

ROSTER = {"hg1": "Alpha Stone", "hg2": "Bravo Reed"}


def _call(kind, ids=(), declined=None, sure=True, ask=True):
    p = {"kind": kind, "targets": {"ids": list(ids)}, "words": "x", "pressed": [], "sure": sure}
    if declined is not None:
        p["declined"] = declined
    if kind == "source-ask" and ask is not False:
        p["putAsQuestion"] = True
    return [{"name": rc.TOOL_NAME, "arguments": {"proposals": [p]}}]


def test_the_two_kinds_are_known_and_game_changing():
    assert "source-ask" in rc.KINDS and "source-answer" in rc.KINDS
    assert "source-ask" in rc.GAME_CHANGING and "source-answer" in rc.GAME_CHANGING
    assert "declined" in rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]["properties"]


def test_validate_keeps_roster_ids_and_a_sure_decline_only():
    ans = rc.validate(_call("source-answer", ["hg1", "ghost"], declined=True), roster=ROSTER, rooms=[])
    assert ans[0]["targets"]["ids"] == [] and ans[0]["declined"] is True  # declined plus a named id contradicts itself: the id is dropped (dev source row 14)
    guess = rc.validate(_call("source-answer", [], declined=True, sure=False), roster=ROSTER, rooms=[])
    assert guess[0]["kind"] == "talk" and "declined" not in guess[0]  # a guess is no answer


def test_source_from_reads_the_typed_ask_the_typed_answer_and_none():
    f = lambda calls: rd.source_from(rc.validate(calls, roster=ROSTER, rooms=[]), roster=ROSTER)
    assert f(_call("source-ask", ["hg2"])) == {"kind": "ask", "who": ["hg2"]}
    assert f(_call("source-ask")) == {"kind": "ask", "who": []}
    assert f(_call("source-answer", ["hg1"])) == {"kind": "answer", "named": ["hg1"]}
    assert f(_call("source-answer", [], declined=True)) == {"kind": "answer", "named": [], "declined": True}
    assert f(_call("talk", ["hg1"])) == {"kind": "none"}
    assert rd.source_from([], roster=ROSTER) == {"kind": "none"}


def test_the_engine_call_for_that_message_carries_the_reading_and_no_other_does(monkeypatch):
    sent = []

    async def fake_call(tool, args, user=None):
        sent.append((tool, args))
        return {}

    monkeypatch.setattr(oe, "_call", fake_call)
    oe.note_source_read("u", "m7", {"kind": "answer", "named": ["hg1"], "declined": True})
    asyncio.new_event_loop().run_until_complete(oe.resolve_player_move("words", "move:m7", user="u", skip=["move", "bed"]))
    assert sent[-1][1]["source"] == {"kind": "answer", "named": ["hg1"], "declined": True}
    asyncio.new_event_loop().run_until_complete(oe.resolve_player_move("words", "move:m8", user="u"))  # another message: nothing stale rides along
    assert "source" not in sent[-1][1]
    asyncio.new_event_loop().run_until_complete(oe.resolve_player_move("I take a bed.", "actfirst-bed:m7:0", user="u"))
    assert "source" not in sent[-1][1]
    oe.note_source_read("u", "m9", {"kind": "none"})
    asyncio.new_event_loop().run_until_complete(oe.resolve_player_move("words", "move:m9", user="u"))
    assert sent[-1][1]["source"] == {"kind": "none"}
    oe.note_source_read("u", None, None)


def _corpus():
    import importlib.util, os
    spec = importlib.util.spec_from_file_location("_rc1678", os.path.join(os.path.dirname(__file__), "_reading_corpus.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_source_rows_cover_asks_answers_a_decline_a_ruled_out_name_and_near_misses():
    rows = _corpus().source_rows()
    kinds = [(r["source"] or {}).get("kind") for r in rows]
    assert kinds.count("ask") >= 5 and kinds.count("answer") >= 10 and kinds.count(None) >= 10
    assert any((r["source"] or {}).get("declined") for r in rows)
    assert any(len(r["roles"]) >= 2 and r["source"] and r["source"]["kind"] == "answer" and not r["source"].get("declined") and len(r["source"]["ids"]) == 1 for r in rows), "a ruled-out name row"
    for r in rows:
        assert r["text"] and r["world"] and r["acts"]


def test_the_source_score_counts_a_wrong_act_as_a_wrong_commit_and_a_near_miss_read_as_none_as_right():
    c = _corpus()
    rows = c.source_rows()
    perfect = []
    for r in rows:
        s = r["source"]
        if s is None:
            perfect.append([{"kind": "talk", "targets": {"ids": []}}])
        elif s["kind"] == "ask":
            perfect.append([{"kind": "source-ask", "putAsQuestion": True, "targets": {"ids": s["ids"]}}])
        else:
            perfect.append([{"kind": "source-answer", "targets": {"ids": s["ids"]}, **({"declined": True} if s.get("declined") else {})}])
    ok = c.source_score_rows(rows, perfect)
    assert ok["rate"] == 1.0 and ok["wrongCommits"] == 0 and ok["missed"] == []
    near = next(i for i, r in enumerate(rows) if r["source"] is None)
    bad = list(perfect)
    bad[near] = [{"kind": "source-answer", "targets": {"ids": ["npc:3"]}}]
    assert c.source_score_rows(rows, bad)["wrong"] == [near]
    ans = next(i for i, r in enumerate(rows) if r["source"] and r["source"]["kind"] == "answer" and not r["source"].get("declined"))
    bad2 = list(perfect)
    bad2[ans] = [{"kind": "source-answer", "targets": {"ids": ["npc:6" if rows[ans]["source"]["ids"] != ["npc:6"] else "npc:2"]}}]
    assert c.source_score_rows(rows, bad2)["wrong"] == [ans]
    bad3 = list(perfect)
    bad3[ans] = [{"kind": "talk", "targets": {"ids": []}}]
    s3 = c.source_score_rows(rows, bad3)
    assert s3["missed"] == [ans] and s3["wrongCommits"] == 0


def test_the_source_kinds_are_described_by_meaning_so_a_report_or_a_third_party_question_is_no_source_act():
    """Dev rows 19 (the player says who told THEM: talk) and 28 (who told another houseguest: ask), and 11 (the answer names the source, never the houseguest addressed)."""
    from src import reading_call as rc
    system = rc.SYSTEM_PROMPT if hasattr(rc, "SYSTEM_PROMPT") else "".join(str(v) for v in vars(rc).values() if isinstance(v, str) and "source-ask" in v)
    assert "THIS houseguest got what they just said" in system and "who told THEM something is talk" in system and "ask" in system
    assert "never one they merely address or mention" in system


def test_a_row_may_accept_another_fair_read_of_the_same_answer_with_its_reason():
    """Dev row 11 returned the source and the origin both ([npc:3, npc:5]); Bravo holds both to blame, so that read is accepted, any other id set is still wrong."""
    from tests._reading_corpus import source_rows, source_score_rows
    rs = source_rows()
    r = rs[11]
    assert r["alsoAccept"] == [["npc:3", "npc:5"]] and r["alsoAcceptWhy"]
    right = [[] for _ in rs]
    def ans(ids): return [{"kind": "source-answer", "targets": {"ids": ids}}]
    for i, row in enumerate(rs):
        if row["source"]:
            right[i] = [{"kind": row["source"]["kind"] == "ask" and "source-ask" or "source-answer", **({"putAsQuestion": True} if row["source"]["kind"] == "ask" else {}), "targets": {"ids": list(row["source"]["ids"])}, **({"declined": True} if row["source"].get("declined") else {})}]
    both = [list(x) for x in right]; both[11] = ans(["npc:3", "npc:5"])
    assert 11 not in source_score_rows(rs, both)["wrong"]
    other = [list(x) for x in right]; other[11] = ans(["npc:3", "npc:2"])
    assert 11 in source_score_rows(rs, other)["wrong"]


def test_a_source_ask_needs_the_reading_to_say_it_is_a_question_put_to_the_houseguest():
    """Dev row 19 (the player TELLS who told them; 4 of 9 runs read it as an ask put to the houseguest who had just passed something on): the flag is required like `toldAsFact`; without it the act is talk, the engine is handed no ask, and the scorer scores the same."""
    told = rc.validate(_call("source-ask", ["hg2"], ask=False), roster=ROSTER, rooms=[])
    assert told[0]["kind"] == "talk" and told[0]["targets"]["ids"] == ["hg2"]
    assert rd.source_from(told, roster=ROSTER) == {"kind": "none"}
    asked = rc.validate(_call("source-ask", ["hg2"]), roster=ROSTER, rooms=[])
    assert asked[0]["kind"] == "source-ask" and rd.source_from(asked, roster=ROSTER) == {"kind": "ask", "who": ["hg2"]}
    from tests._reading_corpus import _source_read
    # the scorer reads the VALIDATED proposals (parse already enforced the flag and drops it from the item): a kept ask scores as an ask, a telling as none
    assert _source_read(told) is None
    assert _source_read(asked) == {"kind": "ask", "ids": ["hg2"]}


def test_a_pledge_of_silence_with_nobody_drawn_out_is_talk_not_confide():
    """ORW-1678 row 27: confide's reassurance belongs to it only while that houseguest is being drawn out about themselves; a pledge of silence about something already told commits nothing, so the row is labelled talk."""
    from src import reading_call as rc
    text = rc._SYSTEM
    assert "only while that houseguest is being drawn out about themselves" in text
    assert "with nobody invited to open up" in text and "is talk" in text
    item = rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]
    what = item["properties"]["promise"]["properties"]["what"]["description"]
    assert "drawing out about themselves" in what and "with nobody invited to open up, is kind talk" in what
    import json, os
    rows = json.load(open(os.path.join(os.path.dirname(__file__), "fixtures", "orw1678_source.json"), encoding="utf-8"))["rows"]
    assert rows[27]["acts"][0]["kind"] == "talk" and rows[27]["source"] is None


def test_corpus_row_178_is_a_wait_until_the_veto_competition_and_the_scorer_checks_the_named_event():
    """ORW-1521: heading out to the veto competition when it is called is a wait until that event; a label that names the event is right only when the reading names that event."""
    import json, os
    from tests import _reading_corpus as corpus
    rows = json.load(open(os.path.join(os.path.dirname(__file__), "fixtures", "orw1289_reading_corpus.json"), encoding="utf-8"))["rows"]
    assert rows[178]["wait"] == {"untilEvent": True, "event": "veto-competition"}
    assert corpus._wait_right(rows[178]["wait"], {"untilEvent": True, "event": "veto-competition"})
    assert not corpus._wait_right(rows[178]["wait"], {"untilEvent": True, "event": "eviction"})
    assert not corpus._wait_right(rows[178]["wait"], {"minutes": 30})
    assert corpus._wait_right({"untilEvent": True}, {"untilEvent": True, "event": "eviction"})  # an unnamed label still accepts any event

def test_source_ask_meaning_is_a_question_put_to_the_houseguest_never_a_telling():
    """ORW-1678 dev source row 19: the player TELLING a houseguest what someone said (whoever it is about, and whatever that houseguest just told the player) is talk; source-ask is a question the player puts and waits on."""
    from src import reading_call as rc
    d = rc._SYSTEM
    i = d.index("source-ask:")
    d = d[i:i + 900]
    assert "puts a question to a houseguest" in d and "waits for the houseguest to name a source" in d
    assert "volunteering, reporting or passing on" in d and "when no houseguest has asked the player who told them, is talk, whoever it is said to, whoever it is about" in d
    assert "answers a houseguest's question about who told THEM is source-answer, never talk" in d  # the guard: the answer case is not swallowed
    k = rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]["properties"]["kind"]["description"]
    assert "put a question to a houseguest about who told them" in k and "with no houseguest having asked, is talk, not this" in k and "answering a houseguest's who-told-you is source-answer" in k

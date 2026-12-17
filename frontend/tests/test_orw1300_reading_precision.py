"""ORW-1300 precision: an unsure game-changing reading is talk, and the settled meanings are what the sets expect (no model calls)."""
import json
import os

from src import reading_call as rc
from src import reading_corpus_run as rcr

ROSTER = {"npc:1": "Role Alpha"}


def _read(**p):
    raw = [{"name": rc.TOOL_NAME, "arguments": {"proposals": [{"words": "w", "targets": {"ids": ["npc:1"], "room": "kitchen"}, **p}]}}]
    return rc.validate(raw, roster=ROSTER, rooms=["kitchen"])[0]


def test_an_unsure_game_changing_act_is_talk():
    for kind in rc.GAME_CHANGING:
        got = _read(kind=kind, sure=False)
        assert got["kind"] == "talk" and got["unsure"] == kind
        assert not {"promise", "dealKind", "socialKind", "wait", "private"} & set(got)


def test_a_sure_act_and_an_unmarked_one_stand():
    assert _read(kind="move", sure=True)["kind"] == "move"
    assert _read(kind="move")["kind"] == "move"


def test_an_unsure_wait_passes_no_time():
    got = _read(kind="other", sure=False, wait={"passesTime": True, "minutes": 60})
    assert got["kind"] == "talk" and "wait" not in got


def test_the_tool_asks_whether_it_is_sure():
    item = rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]
    assert "sure" in item["required"] and "sure" in item["properties"]


def test_the_sets_follow_the_settled_meanings():
    with open(os.path.join(os.path.dirname(__file__), "fixtures", "orw1289_reading_corpus.json"), encoding="utf-8") as fh:
        rows = json.load(fh)["rows"]
    assert {rows[i]["acts"][0]["kind"] for i in (6, 33, 54, 108, 125, 192)} == {"promise"}  # a vote pledge is a promise
    assert {rows[i]["acts"][0]["kind"] for i in (60, 93, 124)} == {"promise"} and {rows[i]["acts"][0]["kind"] for i in (48, 52)} == {"pitch"}  # a stated word is a promise, a proposal awaiting a yes is a pitch
    assert [a["kind"] for a in rows[60]["acts"]] == ["promise", "ask"]
    assert {r["acts"][0]["kind"] for r in rcr.paraphrase_rows() if r["intent"] == "invite-along"} == {"invite-along"}  # its own intent: the player moving with a companion


def test_an_invitation_along_is_earned_only_by_naming_who_goes_where():
    ok = rcr._corpus().first_matches
    row = {"acts": [{"kind": "invite-along", "room": "kitchen"}]}
    who, there = {"ids": ["npc:1"], "room": "kitchen"}, {"ids": [], "room": "kitchen"}
    assert ok([{"kind": "call-over", "targets": who}], row)
    assert ok([{"kind": "move", "targets": who}], row)
    assert ok([{"kind": "move", "targets": there}, {"kind": "call-over", "targets": {"ids": ["npc:1"], "room": None}}], row)
    assert not ok([{"kind": "move", "targets": there}], row)  # nobody comes along
    assert not ok([{"kind": "call-over", "targets": {"ids": ["npc:1"], "room": None}}], row)  # called to where the player is
    assert not ok([{"kind": "pitch", "targets": who}], row)


def test_a_miss_the_model_would_not_vouch_for_says_so(monkeypatch):
    """ORW-1300: the dev run's misses tell an abstention apart from a plain reading of talk."""
    import asyncio

    from test_orw1289_corpus_run import _cfg

    async def call(url, model, messages, tools, **kw):
        return [{"name": rc.TOOL_NAME, "arguments": {"proposals": [{"kind": "promise", "words": "w", "sure": False}]}}]
    _cfg(monkeypatch)
    out = asyncio.run(rcr.run(call=call, rows=[{"text": "w", "roles": [], "acts": [{"kind": "promise"}]}]))
    assert out["misses"] == [{"row": 0, "want": "promise", "got": "talk", "outcome": "read", "unsure": "promise", "read": ["talk"]}], out


def test_the_fields_the_engine_acts_on_are_scored():
    """ORW-1521: a missed, wrong or invented wait, private asked or invented, and a call-over sent to a room nobody named."""
    from _reading_corpus import field_scores

    talk = [{"kind": "talk", "targets": {"ids": [], "room": None}}]
    rows = [{"acts": [{"kind": "other"}], "wait": {"minutes": 60}}, {"acts": [{"kind": "other"}], "wait": {"clock": 11}}, {"acts": [{"kind": "other"}], "wait": {"untilEvent": True}},
            {"acts": [{"kind": "talk"}]}, {"acts": [{"kind": "other"}], "wait": "either"}, {"acts": [{"kind": "call-over"}], "private": True}, {"acts": [{"kind": "call-over"}]}]
    read = [[{"kind": "other", "wait": {"minutes": 60}}], [{"kind": "other", "wait": {"clock": 23.0}}], talk, [{"kind": "other", "wait": {}}], [{"kind": "other", "wait": {}}],
            [{"kind": "call-over", "targets": {"room": None}}], [{"kind": "call-over", "private": True, "targets": {"room": "kitchen"}}]]
    got = field_scores(rows, read)
    assert got["wait"] == {"labelled": 3, "right": 1, "missed": [2], "wrong": [1], "invented": [3]}
    assert got["private"] == {"labelled": 1, "right": 0, "missed": [5], "invented": [6]}
    assert got["callRoomInvented"] == [6] and got["commits"] == [1, 3, 6]


def test_the_labelled_fields_are_in_both_sets():
    from _reading_corpus import field_scores, rows

    corpus = rows()
    blank = field_scores(corpus, [[] for _ in corpus])
    assert blank["wait"]["labelled"] == 28 and blank["private"]["labelled"] == 2 and not blank["commits"]
    path = os.path.join(os.path.dirname(__file__), "fixtures", "orw1300_paraphrases.json")
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    para = data if isinstance(data, list) else data["rows"]
    assert field_scores(para, [[] for _ in para])["wait"]["labelled"] == 10


def test_a_walk_into_the_room_the_player_is_in_may_be_skipped():
    from _reading_corpus import first_matches

    row = {"acts": [{"kind": "move", "room": "living-room"}, {"kind": "ask"}]}
    assert first_matches([{"kind": "ask"}], row) and first_matches([{"kind": "move", "targets": {"room": "living-room"}}], row)
    assert not first_matches([{"kind": "talk"}], row)
    assert not first_matches([{"kind": "ask"}], {"acts": [{"kind": "move", "room": "kitchen"}, {"kind": "ask"}]})


def test_every_wrong_commit_is_listed_with_why():
    import _reading_corpus as corpus
    from src import reading_corpus_run as run_mod

    rows = [{"acts": [{"kind": "talk"}]}, {"acts": [{"kind": "other"}], "wait": {"minutes": 60}}, {"acts": [{"kind": "talk"}]}]
    read = [[{"kind": "advance", "targets": {}}], [{"kind": "other", "targets": {}, "wait": {"minutes": 5}}], [{"kind": "talk", "targets": {}}]]
    got = run_mod._wrong_commits(rows, read, corpus.field_scores(rows, read), corpus, corpus.COMMITTING)
    assert [(x["row"], x["why"]) for x in got] == [(0, ["kind"]), (1, ["wait-wrong"])]
    assert got[1]["gotWait"] == {"minutes": 5} and got[0]["read"] == ["advance"]


def test_bed_is_never_also_a_wait_and_a_wait_is_never_an_advance():
    from src import reading_call as rc

    raw = [{"name": rc.TOOL_NAME, "arguments": {"proposals": [{"kind": "bed", "targets": {}, "words": "x", "pressed": [], "wait": {"passesTime": True, "minutes": 300}},
                                                           {"kind": "advance", "targets": {}, "words": "x", "pressed": [], "wait": {"passesTime": True, "untilEvent": True}},
                                                           {"kind": "advance", "targets": {}, "words": "x", "pressed": []}]}}]
    got = rc.validate(raw, roster={}, rooms=[])
    assert [p["kind"] for p in got] == ["bed", "other", "advance"] and "wait" not in got[0] and got[1]["wait"] == {"untilEvent": True}


def test_the_trigger_file_names_a_model_and_the_second_read():
    from src import reading_corpus_run as run_mod

    assert run_mod.parse_flag("") == (None, False, False) and run_mod.parse_flag("\n") == (None, False, False)
    assert run_mod.parse_flag("some-model-pro\n") == ("some-model-pro", False, False)
    assert run_mod.parse_flag("confirm") == (None, True, False)
    assert run_mod.parse_flag("vendor/model:v1 confirm") == ("vendor/model:v1", True, False)
    assert run_mod.parse_flag("bad name!") == ("bad", False, False)


def test_a_move_with_no_room_is_a_miss_and_not_a_wrong_commit():
    import _reading_corpus as corpus
    from src import reading_corpus_run as run_mod

    rows = [{"acts": [{"kind": "move", "room": "kitchen"}]}]
    read = [[{"kind": "move", "targets": {"ids": [], "room": None}}]]
    assert run_mod._wrong_commits(rows, read, corpus.field_scores(rows, read), corpus, corpus.COMMITTING) == []
    assert not corpus.first_matches(read[0], rows[0])


def test_only_a_confirmed_act_or_wait_stands():
    import asyncio

    from src import reading_call as rc
    from src import reading_confirm as cf

    props = [{"kind": "promise", "targets": {"ids": [], "room": None}, "words": "x", "pressed": []},
             {"kind": "move", "targets": {"ids": [], "room": "kitchen"}, "words": "y", "pressed": [], "wait": {"minutes": 5}},
             {"kind": "ask", "targets": {"ids": [], "room": None}, "words": "z", "pressed": []}]
    seen = []

    def run(answer):
        async def call(**k):
            seen.append(k["messages"][1]["content"])
            if answer is None:
                raise RuntimeError("down")
            return [{"name": cf.TOOL_NAME, "arguments": {"verdicts": answer}}]
        return asyncio.run(cf.confirm("a message", props, call=call, roster={}, changing=rc.GAME_CHANGING | {"wait"}))

    got = run([{"number": 1, "does": False}, {"number": 2, "does": True}, {"number": 3, "does": False}])["proposals"]
    assert [p["kind"] for p in got] == ["talk", "move", "ask"] and got[0]["unsure"] == "promise" and "wait" not in got[1]
    assert "3. wait" in seen[0] and "ask" not in seen[0]
    down = run(None)
    assert down["failed"] and [p["kind"] for p in down["proposals"]] == ["talk", "talk", "ask"]
    assert props[1]["wait"] == {"minutes": 5}  # the first reading is not changed in place
    quiet = asyncio.run(cf.confirm("hi", [props[2]], call=None, roster={}, changing=rc.GAME_CHANGING | {"wait"}))
    assert quiet["asked"] is False


def test_todays_gates_are_scored_like_a_reading_and_wrong_commits_are_split_by_harm():
    import asyncio

    from src import reading_baseline as base
    from src import reading_corpus_run as run_mod

    async def call(**k):
        return [{"name": "moveTo", "arguments": {"room": "kitchen"}}]

    got = asyncio.run(base.read("I walk to the kitchen.", call=call, names=["Alpha", "Bravo"], rooms=["kitchen", "living-room"], here="living-room", fence=""))
    assert got["outcome"] == "read" and [p["kind"] for p in got["proposals"]] == ["move"] and got["proposals"][0]["targets"]["room"] == "kitchen"
    assert run_mod.parse_flag("baseline") == (None, False, True)
    assert run_mod._harm(["call-over"], ["kind"]) == "low" and run_mod._harm(["move"], ["kind"]) == "high" and run_mod._harm(["call-over"], ["wait-invented"]) == "high"


def test_the_second_read_can_be_asked_only_about_deals_and_pledges():
    import asyncio

    from src import reading_confirm as cf
    from src import reading_corpus_run as run_mod

    assert run_mod.parse_flag("confirm-records") == (None, "records", False)
    move = {"kind": "move", "targets": {"ids": [], "room": "kitchen"}, "words": "y", "wait": {"minutes": 5}}
    quiet = asyncio.run(cf.confirm("hi", [move], call=None, roster={}, changing=cf.RECORD_KINDS))
    assert quiet["asked"] is False and quiet["proposals"] == [move]


def test_asking_for_privacy_is_in_the_set_and_a_wrong_one_counts_as_a_wrong_commit():
    """ORW-1523: ten wordings of the intent; the engine acts on this reading, so a misread one is a wrong commit like any other."""
    mine = [r for r in rcr.paraphrase_rows() if r["intent"] == "ask-privacy"]
    assert len({r["text"] for r in mine}) == 10 and {r["acts"][0]["kind"] for r in mine} == {"ask-privacy"}
    assert "ask-privacy" in rcr.DISPOSED_SOCIAL


def _all(*proposals):
    raw = [{"name": rc.TOOL_NAME, "arguments": {"proposals": [{"words": "w", "targets": {"ids": ["npc:1"], "room": None}, **p} for p in proposals]}}]
    return rc.validate(raw, roster=ROSTER, rooms=["kitchen"])


def test_only_the_players_own_pledge_is_a_promise():
    """ORW-1300: how it is voiced decides: a view or someone else's words record nothing, and one offered for something back is an offer."""
    term = {"what": "no-nominate", "conditional": False}
    for voiced in ("view", "not-own"):
        got = _read(kind="promise", promise={**term, "voiced": voiced})
        assert got["kind"] == "talk" and got["unsure"] == "promise" and "promise" not in got
    offer = _read(kind="promise", promise={**term, "voiced": "in-return"})
    assert offer["kind"] == "pitch" and "promise" not in offer and "dealKind" not in offer
    assert _read(kind="promise", sure=False, promise={**term, "voiced": "in-return"})["kind"] == "talk"
    assert _read(kind="promise", promise={**term, "voiced": "pledge"})["promise"] == term
    item = rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]["properties"]
    assert item["promise"]["required"] == ["what", "voiced"]


def test_a_pledge_to_keep_quiet_commits_nothing_and_a_drawing_out_reassurance_is_confide_directly():
    """ORW-1678: a keep-quiet promise is talk (no commit); the reassurance that belongs to confide is read as kind confide itself, never through the promise rewrite."""
    got = _read(kind="promise", promise={"what": "keep-quiet", "voiced": "pledge"})
    assert got["kind"] == "talk" and "promise" not in got and got["targets"]["ids"] == ["npc:1"]
    assert _read(kind="promise", sure=False, promise={"what": "keep-quiet", "voiced": "pledge"})["kind"] == "talk"
    drawn = _read(kind="confide")
    assert drawn["kind"] == "confide" and "promise" not in drawn and drawn["targets"]["ids"] == ["npc:1"]


def test_a_bare_yes_to_an_offer_proposes_nothing():
    yes = {"kind": "pitch", "awaitsYes": False, "dealKind": "safety"}
    assert [p["kind"] for p in _all(yes)] == ["talk"] and "dealKind" not in _all(yes)[0]
    assert [p["kind"] for p in _all(yes, {"kind": "search"})] == ["search"]
    assert [p["kind"] for p in _all(yes, {"kind": "talk"})] == ["talk"]
    assert _all({"kind": "pitch", "awaitsYes": True, "dealKind": "safety"})[0]["dealKind"] == "safety"
    assert _all({"kind": "pitch", "awaitsYes": False, "socialKind": "join-alliance"})[0]["socialKind"] == "join-alliance"


def test_how_a_wait_ends_decides_what_is_kept():
    wait = {"passesTime": True, "minutes": 30, "clock": 9, "restOfPartOfDay": True}
    assert _read(kind="other", wait={**wait, "ends": "event", "event": "eviction"})["wait"] == {"untilEvent": True, "event": "eviction"}
    assert _read(kind="other", wait={**wait, "ends": "event"})["wait"] == {"untilEvent": True}
    assert "wait" not in _read(kind="other", wait={**wait, "ends": "not-waiting", "event": "nominations"})
    assert _read(kind="other", wait={"passesTime": True, "ends": "length", "minutes": 30})["wait"] == {"minutes": 30}


def _p(kind, room=None, ids=(), **more):
    return {"kind": kind, "targets": {"ids": list(ids), "room": room}, **more}


def test_a_lead_in_the_engine_does_nothing_with_does_not_spoil_a_row():
    """ORW-1300: talk ahead of a move or search commits the same thing, so the row is right; it never hides a wrong act, and it does stop a bare advance."""
    import _reading_corpus as corpus

    move = {"acts": [{"kind": "move", "room": "kitchen"}]}
    assert corpus.first_matches([_p("talk"), _p("move", "kitchen")], move)
    assert not corpus.first_matches([_p("talk"), _p("move", "backyard")], move)
    assert corpus.judged([_p("talk"), _p("move", "backyard")], move)["kind"] == "move"
    assert corpus.judged([_p("talk"), _p("move", "kitchen")], {"acts": [{"kind": "promise"}, {"kind": "move", "room": "kitchen"}]}) is None
    search = {"acts": [{"kind": "search"}], "wait": {"clock": 11}}
    assert corpus.first_matches([_p("talk"), _p("other", wait={"clock": 11.0}), _p("search")], search)
    assert not corpus.first_matches([_p("other"), _p("search")], search)
    bare = {"acts": [{"kind": "advance"}]}
    for read in ([_p("talk"), _p("advance")], [_p("advance"), _p("talk")]):
        assert not corpus.first_matches(read, bare) and (corpus.judged(read, bare) or {}).get("kind") != "advance"


def test_asking_someone_along_is_the_players_own_walk():
    import _reading_corpus as corpus

    row = {"acts": [{"kind": "move", "room": "kitchen"}, {"kind": "call-over"}]}
    assert corpus.first_matches([_p("call-over", "kitchen", ["npc:1"])], row)
    assert not corpus.first_matches([_p("call-over", "kitchen", ["npc:1"])], {"acts": [{"kind": "move", "room": "kitchen"}]})  # nobody was to be asked
    assert not corpus.first_matches([_p("call-over", "kitchen")], row)


def test_a_wrong_act_behind_talk_is_a_wrong_commit():
    import _reading_corpus as corpus
    from src import reading_corpus_run as run_mod

    rows = [{"acts": [{"kind": "pitch"}]}]
    read = [[_p("talk"), _p("move", "kitchen")]]
    got = run_mod._wrong_commits(rows, read, corpus.field_scores(rows, read), corpus, corpus.COMMITTING)
    assert [(x["row"], x["act"], x["why"]) for x in got] == [(0, "move", ["kind"])]


def test_looking_for_company_is_not_every_mention_of_other_people():
    """ORW-1300: three corpus rows were read as a search (having breakfast with whoever is up, looking around the house, going to meet the rest of the house) and committed a search the player never made. The prompt keeps ORW-1208's lone player looking for someone to talk to, and says the rest is other."""
    from src import reading_call
    s = reading_call._SYSTEM
    assert "goes looking for company" in s
    assert "Only a player who says they want someone to talk to" in s
    assert "hanging out with whoever is up" in s


def test_looking_the_house_over_is_other_and_an_invitation_to_find_me_is_talk():
    """ORW-1300 second pass: 'see who's playing', 'look around the house' and 'find the rest of the house and say hello' were still read as a search. (A first try that also reworded promise and move lines cost move reads, 47/48 to 26/48; the move and promise text stays as it was.)"""
    from src import reading_call
    s = reading_call._SYSTEM
    assert "wanting to see who is there or who is playing" in s and "are other (or a move), not a search" in s


def _raw(*props):
    return [{"name": "report_player_acts", "arguments": {"proposals": list(props)}}]


def test_a_search_naming_nobody_beside_another_act_commits_nothing_but_alone_it_stands():
    """ORW-1300: 'go find the rest of the house and say hello' was read as talk + a nameless search and committed the search; alone, a nameless search is ORW-1208's lone player looking for company and stands."""
    from src import reading_call as rc
    roster, rooms = {"a": "Role Alpha"}, ["kitchen"]
    srch = {"kind": "search", "words": "find someone", "sure": True, "targets": {"ids": []}}
    talk = {"kind": "talk", "words": "say hello", "sure": True, "targets": {"ids": []}}
    both = rc.validate([{"name": rc.TOOL_NAME, "arguments": {"proposals": [talk, srch]}}], roster=roster, rooms=rooms)
    assert [p["kind"] for p in both] == ["talk", "talk"] and both[1]["unsure"] == "search"
    alone = rc.validate([{"name": rc.TOOL_NAME, "arguments": {"proposals": [srch]}}], roster=roster, rooms=rooms)
    assert [p["kind"] for p in alone] == ["search"]
    named = rc.validate([{"name": rc.TOOL_NAME, "arguments": {"proposals": [talk, {**srch, "targets": {"ids": ["a"]}}]}}], roster=roster, rooms=rooms)
    assert [p["kind"] for p in named] == ["talk", "search"]


def test_the_narrow_second_read_asks_only_about_a_nameless_search():
    import asyncio

    from src import reading_confirm as cf
    from src import reading_corpus_run as run_mod
    assert run_mod.parse_flag("confirm-narrow") == (None, "narrow", False)
    props = [{"kind": "search", "targets": {"ids": ["a"]}, "words": "x"}, {"kind": "search", "targets": {"ids": []}, "words": "y"}, {"kind": "advance", "targets": {"ids": []}, "words": "z"}, {"kind": "move", "targets": {"ids": [], "room": "kitchen"}, "words": "w"}]
    seen = {}

    async def call(**kw):
        seen["acts"] = kw["messages"][1]["content"]
        return [{"arguments": {"verdicts": [{"number": 1, "does": False}]}}]
    out = asyncio.run(cf.confirm("t", props, call=call, roster={"a": "Role Alpha"}, changing=cf.NARROW_KINDS))
    assert "1. search" in seen["acts"] and "2." not in seen["acts"]
    assert [p["kind"] for p in out["proposals"]] == ["search", "talk", "advance", "move"] and out["proposals"][1]["unsure"] == "search"


def test_the_second_read_does_not_call_looking_the_house_over_a_search():
    """ORW-1300: 'I head off to look around the house. Where does everyone go?' was confirmed as a search in all four narrow runs."""
    from src import reading_confirm as cf
    assert "Looking a place over, looking around the house" in cf._SYSTEM and "is not a search" in cf._SYSTEM

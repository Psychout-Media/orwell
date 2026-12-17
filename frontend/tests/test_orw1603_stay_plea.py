"""ORW-1603 slice 3: the player's plea to stay reaches the engine through the turn reading's typed `asksToStay` (never by matching their words), through the existing askForPrivacy tool. Roles only."""
import asyncio
import importlib

rc = importlib.import_module("src.reading_call")
rd = importlib.import_module("src.reading_dispose")
eng = importlib.import_module("src.orwell_engine")

ROSTER = {"npc:a": "the Partner", "npc:b": "the Other"}


def _read(**extra):
    raw = [{"name": rc.TOOL_NAME, "arguments": {"proposals": [{"kind": "talk", "targets": {"ids": ["npc:a"], "room": None}, "words": "stay with me", **extra}]}}]
    return rc.validate(raw, roster=ROSTER, rooms=["kitchen"])


def test_the_extraction_keeps_a_sure_plea_as_a_typed_flag_and_nothing_else_does():
    assert _read(asksToStay=True)[0].get("asksToStay") is True
    assert "asksToStay" not in _read()[0]
    assert "asksToStay" not in _read(asksToStay="yes")[0]
    assert "asksToStay" not in _read(asksToStay=True, sure=False)[0]
    props = rc.TOOL_SCHEMA["function"]["parameters"]["properties"]["proposals"]["items"]["properties"] if hasattr(rc, "TOOL_SCHEMA") else None
    if props is not None:
        assert props["asksToStay"]["type"] == "boolean"


def test_the_flag_is_disposed_through_the_existing_privacy_tool_with_stay_and_no_words_are_read():
    calls = []

    class Eng:
        async def ask_for_privacy(self, ids, **kw):
            calls.append((ids, kw))
            return {"outcome": "asked", "answers": [{"id": "npc:a", "name": "the Partner", "left": False}]}

    # the words say it plainly but carry no typed flag: nothing is sent
    plain = _read()
    assert asyncio.run(rd.dispose_stay(plain, user="u", text="stay with me please", client_msg_id="m1", engine=Eng())) is False and calls == []
    flagged = _read(asksToStay=True)
    assert asyncio.run(rd.dispose_stay(flagged, user="u", text="x", client_msg_id="m1", engine=Eng())) is True
    assert calls == [(["npc:a"], {"stay": True, "idempotency_key": "stay:m1", "user": "u"})]  # the plea goes to the houseguest the act names
    calls.clear()
    named = [{"kind": "talk", "targets": {"ids": ["npc:b"]}, "words": "x", "sure": True, "asksToStay": True}]
    assert asyncio.run(rd.dispose_stay(named, user="u", text="x", client_msg_id="m2", engine=Eng())) is True
    assert calls == [(["npc:b"], {"stay": True, "idempotency_key": "stay:m2", "user": "u"})]  # the plea goes to the houseguest the act names: the engine weighs it only when that is the one being taken away


def test_the_engine_wrapper_sends_stay():
    sent = {}

    async def fake_call(name, args, user=None):
        sent.update(name=name, args=args)
        return {"outcome": "nobody", "answers": []}

    orig = eng._call
    eng._call = fake_call
    try:
        asyncio.run(eng.ask_for_privacy(None, stay=True, user="u"))
    finally:
        eng._call = orig
    assert sent["name"] == "askForPrivacy" and sent["args"] == {"stay": True}


def test_the_pledge_meaning_leaves_out_a_question_and_the_players_own_plan_to_stay_or_wait():
    """ORW-899: dev stay row 18 ("I will stay and wait for you") flickered into a promise; the player's own whereabouts are no pledge on a game matter."""
    from src import reading_call as rc
    pledge = rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]["properties"]["promise"]["properties"]["voiced"]["description"]
    assert "never a pledge" in pledge and "own plan, no pledge on a game matter" in pledge


def test_the_stay_meaning_counts_only_a_plea_made_to_the_one_taken_away_and_never_the_players_own_plan():
    """Dev stay rows 12 and 18 (acts: asksToStay true on a plea to someone not being taken away; and on the player saying they themselves will stay)."""
    from src import reading_call as rc
    d = rc.tool_schema()["function"]["parameters"]["properties"]["proposals"]["items"]["properties"]["asksToStay"]["description"]
    assert "made TO the very houseguest who is being taken away" in d and "what THEY will do themselves" in d and "letting them go" in d

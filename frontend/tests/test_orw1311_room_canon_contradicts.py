"""ORW-1311 (TC-5.1): the extraction is shown the room's established details with ids and may name the one a new feature contradicts; the engine verifies the id. Stub model and stub engine; roles only."""
import asyncio
import importlib
import json

rc = importlib.import_module("src.orwell_room_canon")
NARRATION = "The red kettle clicked off on the counter while everyone talked about the vote, and the room felt warm. " * 2


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


def test_a_feature_naming_an_established_id_is_written_with_contradicts():
    sent, seen = [], {}

    async def llm(messages):
        seen["user"] = messages[-1]["content"]
        return json.dumps({"features": [{"feature": "the red kettle", "contradicts": "canon:3"}]})

    async def write(payload):
        sent.append(payload)
        return {"accepted": False, "reason": "contradicts-canon"}

    _run(rc.capture_room_canon(NARRATION, "kitchen", llm, write, [{"id": "canon:3", "text": "a chipped green kettle"}]))
    assert "canon:3: a chipped green kettle" in seen["user"]               # the model is shown the established detail with its id
    assert sent == [{"roomId": "kitchen", "feature": "the red kettle", "contradicts": "canon:3"}]


def test_an_id_the_model_was_not_shown_is_dropped_and_the_feature_stays_a_plain_detail():
    sent = []

    async def llm(messages):
        return json.dumps({"features": [{"feature": "a blue vase", "contradicts": "canon:99"}]})

    async def write(payload):
        sent.append(payload)
        return {"accepted": True}

    _run(rc.capture_room_canon(NARRATION, "kitchen", llm, write, [{"id": "canon:3", "text": "a chipped green kettle"}]))
    assert sent == [{"roomId": "kitchen", "feature": "a blue vase"}]


def test_with_nothing_established_the_prompt_and_the_write_are_as_before():
    sent, seen = [], {}

    async def llm(messages):
        seen["user"] = messages[-1]["content"]
        return json.dumps({"features": ["a blue vase"]})

    async def write(payload):
        sent.append(payload)
        return {"accepted": True}

    _run(rc.capture_room_canon(NARRATION, "kitchen", llm, write))
    assert "ALREADY ESTABLISHED" not in seen["user"] and sent == [{"roomId": "kitchen", "feature": "a blue vase"}]


def test_the_old_string_list_helper_still_returns_strings():
    assert rc.clean_features({"features": ["a blue vase", {"feature": "a red lamp", "contradicts": "canon:1"}]}) == ["a blue vase", "a red lamp"]

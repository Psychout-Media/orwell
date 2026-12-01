"""ORW-223 slice 1: the FE half of the room-canon write-back (canon ledger v1, house map only).

The extraction is injectable, so no live model is needed. Pins: exactly {roomId, feature} is sent, over-long / non-string /
duplicate features are dropped before the engine ever sees them, a failing model or engine is silent, and the engine wrapper
dispatches the registered tool name."""
import asyncio

from src import orwell_room_canon as rc

LONG = "The kitchen light buzzed over the island while someone hummed and the fridge door swung open and closed again."


def run(coro):
    return asyncio.run(coro)


def test_clean_features_bounds():
    out = rc.clean_features({"features": ["  a chipped\nmug  ", "a chipped mug", "x" * 121, 7, "", "a faded blanket", "a third thing"]})
    assert out == ["a chipped mug", "a faded blanket"]  # normalized, de-duplicated, over-long dropped, capped at 2
    assert rc.clean_features(None) == [] and rc.clean_features({"features": "nope"}) == []


def test_writes_exactly_room_and_feature():
    sent = []

    async def llm(_m):
        return 'thinking... {"features":["a chipped mug on the ledge"]}'

    async def write(p):
        sent.append(p)
        return {"accepted": True, "entryId": "canon:1"}

    assert run(rc.capture_room_canon(LONG, "kitchen", llm, write)) == 1
    assert sent == [{"roomId": "kitchen", "feature": "a chipped mug on the ledge"}]


def test_skips_short_narration_missing_room_and_empty_extraction():
    calls = []

    async def llm(_m):
        calls.append(1)
        return '{"features":[]}'

    async def write(_p):
        raise AssertionError("must not write")

    assert run(rc.capture_room_canon("short", "kitchen", llm, write)) == 0 and not calls
    assert run(rc.capture_room_canon(LONG, None, llm, write)) == 0 and not calls
    assert run(rc.capture_room_canon(LONG, "kitchen", llm, write)) == 0 and calls


def test_failures_are_silent_and_refusals_are_not_counted():
    async def boom(_m):
        raise RuntimeError("model down")

    async def never(_p):
        raise AssertionError("must not write")

    assert run(rc.capture_room_canon(LONG, "kitchen", boom, never)) == 0

    async def llm(_m):
        return '{"features":["a hidden hatch"]}'

    async def refuse(_p):
        return {"accepted": False, "reason": "lexicon"}

    assert run(rc.capture_room_canon(LONG, "kitchen", llm, refuse)) == 0

    async def broken(_p):
        raise RuntimeError("engine down")

    assert run(rc.capture_room_canon(LONG, "kitchen", llm, broken)) == 0


def test_engine_wrapper_dispatches_the_registered_tool(monkeypatch):
    from src import orwell_engine as oe
    seen = {}

    async def fake_call(tool, args, user=None):
        seen.update(tool=tool, args=args, user=user)
        return {"accepted": True}

    monkeypatch.setattr(oe, "_call", fake_call)
    assert run(oe.record_room_canon("kitchen", "a chipped mug", user="u")) == {"accepted": True}
    assert seen == {"tool": "recordRoomCanon", "args": {"roomId": "kitchen", "feature": "a chipped mug"}, "user": "u"}


def test_orw1066_the_tail_of_a_long_narration_is_read_and_refusals_are_counted(monkeypatch):
    from src import log_rings
    seen_fail, prompts = [], []
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda cls, exc, **kw: seen_fail.append(cls))
    long_narr = ("The house hums. " * 200) + "At the end a chipped mug sits on the ledge of the bedroom window."

    async def llm(m):
        prompts.append(m[1]["content"])
        return '{"features":["a chipped mug on the ledge"]}'

    async def write(_p):
        return {"accepted": False, "reason": "locked"}

    before = rc.discard_counts().get("refused-locked", 0)
    assert run(rc.capture_room_canon(long_narr, "bedroom", llm, write)) == 0
    assert "chipped mug sits on the ledge" in prompts[0]  # the tail reaches the extractor (1500 head chars missed it)
    assert "room where the scene ENDS" in rc._SYSTEM.replace("ONLY of the", "ONLY of the")
    assert rc.discard_counts().get("refused-locked", 0) == before + 1
    assert seen_fail == ["room-canon:refused-locked"]


def test_orw1229_a_lexicon_refusal_is_retried_once_with_a_synonym_then_recorded_as_a_known_gap(monkeypatch):
    from src import log_rings
    fails = []
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda cls, exc, **kw: fails.append((cls, kw.get("corrected"))))
    sent = []

    async def llm(_m):
        return '{"features":["plate on the slab table"]}'

    async def write(p):
        sent.append(p["feature"])
        return {"accepted": "plate" not in p["feature"].split(), "reason": "lexicon"}

    assert run(rc.capture_room_canon(LONG, "living-room", llm, write)) == 1
    assert sent == ["plate on the slab table", "dish on the slab table"] and fails == []

    sent.clear()

    async def llm2(_m):
        return '{"features":["a hidden hatch"]}'

    async def refuse(p):
        sent.append(p["feature"])
        return {"accepted": False, "reason": "lexicon"}

    assert run(rc.capture_room_canon(LONG, "kitchen", llm2, refuse)) == 0
    assert sent == ["a hidden hatch"]  # nothing to map: no pointless retry
    assert len(fails) == 1 and fails[0][0] == "room-canon:refused-lexicon" and "known gap" in fails[0][1]

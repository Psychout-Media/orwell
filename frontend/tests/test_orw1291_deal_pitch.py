"""ORW-1291 (TC-3.3 criterion 3 slice): `dealConsent` reaches the narrator only on a turn the reading says had a pitch. Only an explicit False is sent."""
import asyncio
import importlib

rt = importlib.import_module("src.reading_turn")
eng = importlib.import_module("src.orwell_engine")


def test_deal_pitch_of():
    assert rt.deal_pitch_of(None) is None
    assert rt.deal_pitch_of({"outcome": "fallback:error", "proposals": [{"kind": "pitch"}]}) is None
    assert rt.deal_pitch_of({"outcome": "read", "proposals": [{"kind": "talk"}, {"kind": "pitch"}]}) is True
    assert rt.deal_pitch_of({"outcome": "read", "proposals": [{"kind": "talk"}]}) is False


def test_only_an_explicit_false_is_sent(monkeypatch):
    sent = []

    async def fake_call(tool, args, user=None, timeout=None):
        sent.append(args)
        return {}
    monkeypatch.setattr(eng, "_call", fake_call)
    for val, want in ((False, True), (True, False), (None, False)):
        eng.set_deal_pitch("u1291", val)
        asyncio.run(eng.get_moment_prompt(user="u1291"))
        assert ("dealPitch" in sent[-1]) is want, val
    eng.set_deal_pitch("u1291", False); eng.set_deal_pitch("u1291", None)
    asyncio.run(eng.get_moment_prompt(user="u1291"))
    assert "dealPitch" not in sent[-1]

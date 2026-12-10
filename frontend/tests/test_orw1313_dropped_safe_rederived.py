"""ORW-1313 (TC-5.3): a houseguest's "safe" assurance the one check dropped (its draft was rewritten) is re-derived from the SHOWN reply, as a safe assurance. Real game-turn loop and the real
voiced-promise back-fill, stubbed model and engine. Before the fix the back-fill knew only the typed vote / evict / loyal promises, so "you're safe with me" was thrown away as malformed."""
import json

import pytest

from test_one_check_wired import _on, _rw  # noqa: F401
from test_one_check_wired_review import _drive2
from test_orw1235_whole_reply import _PHANTOM
from test_orw1313_shown_promise_real_loop import STATE, T_ID, TAL, ANA, _RealToolPath

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off"), pytest.mark.usefixtures("converted_rules_promoted")]

SAFE_LINE = f"{TAL} leans across the counter. \"You're safe with me this week, I promise.\" {ANA} pretends not to hear."
REWRITE = f"{TAL} leans across the counter. \"You're safe with me this week, I promise.\" {ANA} keeps stirring her tea."
RI = [{"name": "recordInteraction", "arguments": json.dumps({"content": f"{TAL} told the player they are safe.", "withIds": [T_ID], "assurance": {"kind": "safe", "by": T_ID}})}]


@pytest.fixture(autouse=True)
def _reading_call_off(monkeypatch):
    monkeypatch.setenv("ORWELL_READING_CALL", "0")


class _ExtractionProxy(_RealToolPath):
    """Real recordInteraction tool, plus the utility model's extraction answering the back-fill's promise question with a safe assurance."""

    def setattr(self, target, name, value=None, raising=True):
        import src.llm_core as lc
        if target is lc and name == "llm_call_async":
            stub = value

            async def call(*a, **k):
                body = json.dumps(k.get("messages") or "")
                if "Find every promise a HOUSEGUEST" in body:
                    return json.dumps({"promises": [{"by": T_ID, "about": "player", "kind": "safe", "line": "You're safe with me this week, I promise."}]})
                return await stub(*a, **k)
            value = call
        return super().setattr(target, name, value, raising=raising)


@pytest.fixture
def engine(monkeypatch):
    import importlib
    from src import orwell_engine as oe
    importlib.import_module("src.shown_promise_gate").reset_for_tests()
    scenes, held = [], []

    async def ri(content, with_ids=None, *a, **k):
        scenes.append({"content": content, "with_ids": with_ids, **k})
        return {"eventId": f"e{len(scenes)}"}
    monkeypatch.setattr(oe, "record_interaction", ri)

    async def rha(from_id, kind, with_ids=None, user=None):
        held.append({"from": from_id, "kind": kind, "with": with_ids})
        return {"accepted": True}
    monkeypatch.setattr(oe, "record_held_assurance", rha, raising=False)

    async def here(user=None):
        return []
    monkeypatch.setattr(oe, "open_ledger_here", here)
    yield scenes, held
    importlib.import_module("src.shown_promise_gate").reset_for_tests()


def test_a_safe_assurance_the_check_dropped_is_re_derived_from_the_shown_reply(monkeypatch, engine):
    scenes, held = engine
    _on(monkeypatch)
    _rw(monkeypatch, REWRITE)
    shown, _c, _r = _drive2(_ExtractionProxy(monkeypatch, scenes), [{"deltas": [SAFE_LINE + " " + _PHANTOM], "calls": RI}, {"deltas": []}], state=STATE, owner="o1313-safe")
    assert shown.strip() == REWRITE
    assert all("assurance" not in s for s in scenes), "the draft's assurance was held, not sent with the scene"
    assert held == [{"from": T_ID, "kind": "safe", "with": None}], "the shown reply still stands behind it: written once, as a safe assurance"

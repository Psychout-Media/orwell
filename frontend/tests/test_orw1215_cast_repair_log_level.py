"""ORW-1215: a cast-coherence repair that floored nothing worked as designed. It stays in the failure ledger and RED-eligible (#1842), but its log line is INFO,
so ERROR is left for a floored (prose-stripped) cast and real errors are not buried among routine ones. Roles only."""
import importlib

import pytest

ep = importlib.import_module("src.enrichment_policy")


class _Rec:
    def __init__(self): self.lines = []
    def error(self, m, *a, **k): self.lines.append(("error", m))
    def info(self, m, *a, **k): self.lines.append(("info", m))
    def warning(self, m, *a, **k): self.lines.append(("warning", m))
    def debug(self, m, *a, **k): pass


@pytest.fixture
def rec(monkeypatch):
    r = _Rec()
    monkeypatch.setattr(ep, "logger", r)
    ep.clear_failures()
    yield r
    ep.clear_failures()


def test_default_failure_still_logs_at_error(rec):
    ep.record_runtime_failure("u", "cast-coherence", "a real failure")
    assert [lv for lv, _ in rec.lines] == ["error"]


def test_info_level_keeps_ledger_entry_but_not_an_error_line(rec):
    ep.record_runtime_failure("u", "cast-coherence", "repaired 2 and floored 0", log_level="info")
    assert [lv for lv, _ in rec.lines] == ["info"]
    assert len([f for f in ep.failures("u") if f["callClass"] == "cast-coherence"]) == 1


def _create(run, ti, oe, monkeypatch, repaired, floored):
    ti_mod = importlib.import_module("src.tool_implementations")
    house = [{"id": "player", "name": "The Player"}] + [{"id": f"npc:{i}", "name": f"H{i}"} for i in range(1, 4)]
    coh = {"repaired": repaired, "floored": floored, "houseguests": [{"id": "npc:1", "action": "repaired", "fields": ["x"]}]}

    async def fake_create(*a, **k):
        return {"started": True, "house": house, "castCoherence": coh,
                "portraitPrompts": [{"houseguestId": h["id"], "name": h["name"], "prompt": "p"} for h in house]}
    async def fake_state(*a, **k):
        return {"started": False}
    monkeypatch.setattr(oe, "create_character", fake_create)
    monkeypatch.setattr(oe, "get_game_state", fake_state)
    cid = importlib.import_module("src.orwell_cast_identity")
    monkeypatch.setattr(cid, "kickoff_identity", lambda *a, **k: None)
    run(ti_mod.do_create_character('{"playerName":"P"}', owner="carol"))


def test_game_start_repair_logs_info_and_a_floored_cast_logs_error(rec, run, monkeypatch):
    ti = importlib.import_module("src.tool_implementations")
    oe = importlib.import_module("src.orwell_engine")
    _create(run, ti, oe, monkeypatch, repaired=2, floored=0)
    mine = [lv for lv, m in rec.lines if "cast-coherence" in m]
    assert mine == ["info"], rec.lines
    rec.lines.clear(); ep.clear_failures()
    _create(run, ti, oe, monkeypatch, repaired=1, floored=1)
    assert [lv for lv, m in rec.lines if "cast-coherence" in m] == ["error"], rec.lines

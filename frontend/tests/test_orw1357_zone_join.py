"""ORW-1357 point 2: the web tier asks the engine to bring the player's zone to the conversation once per live message, before the briefing, behind ORWELL_ZONE_FOLLOWS_PLAYER (on by default). Roles only."""
import asyncio
from pathlib import Path

from src import orwell_player_move as pm
from src.settings import zone_follows_player_enabled


class FakeEngine:
    def __init__(self, zone="poolside", present=None):
        self.zone = zone
        self.present = present if present is not None else [{"id": "npc:1", "name": "Hana Quill"}, {"id": "npc:2", "name": "Orrin Vale"}, {"id": "npc:3", "name": "Sela Dray"}]
        self.joins = []
        self.reads = 0

    async def whereabouts(self, user=None):
        self.reads += 1
        return {"room": "backyard", **({"zone": self.zone} if self.zone else {}), "present": self.present}

    async def join_conversation(self, message_id, user=None, target_ids=None):
        self.joins.append((message_id, list(target_ids or [])))
        return {"moved": "houseguest", "zone": self.zone, "with": list(target_ids or [])}


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_setting_is_on_by_default_and_can_be_turned_off(monkeypatch):
    monkeypatch.delenv("ORWELL_ZONE_FOLLOWS_PLAYER", raising=False)
    assert zone_follows_player_enabled() is True
    for off in ("0", "false", "off", "no"):
        monkeypatch.setenv("ORWELL_ZONE_FOLLOWS_PLAYER", off)
        assert zone_follows_player_enabled() is False
    monkeypatch.setenv("ORWELL_ZONE_FOLLOWS_PLAYER", "1")
    assert zone_follows_player_enabled() is True


def test_calls_the_engine_once_with_the_names_the_message_already_carries(monkeypatch):
    monkeypatch.delenv("ORWELL_ZONE_FOLLOWS_PLAYER", raising=False)
    eng = FakeEngine()
    res = run(pm.join_conversation_before_narrator("Hana, can I ask you something?", "u", "msg-1", engine=eng))
    assert eng.joins == [("msg-1", ["npc:1"])]
    assert res["moved"] == "houseguest"


def test_a_message_naming_nobody_sends_no_targets_so_the_engines_no_target_rule_decides(monkeypatch):
    monkeypatch.delenv("ORWELL_ZONE_FOLLOWS_PLAYER", raising=False)
    eng = FakeEngine()
    run(pm.join_conversation_before_narrator("so what is everyone thinking about tonight", "u", "msg-2", engine=eng))
    assert eng.joins == [("msg-2", [])]


def test_setting_off_makes_no_engine_call_at_all(monkeypatch):
    monkeypatch.setenv("ORWELL_ZONE_FOLLOWS_PLAYER", "0")
    eng = FakeEngine()
    assert run(pm.join_conversation_before_narrator("Hana, hi", "u", "msg-3", engine=eng)) is None
    assert eng.joins == [] and eng.reads == 0


def test_a_room_without_zones_makes_no_join_call(monkeypatch):
    monkeypatch.delenv("ORWELL_ZONE_FOLLOWS_PLAYER", raising=False)
    eng = FakeEngine(zone=None)
    assert run(pm.join_conversation_before_narrator("Hana, hi", "u", "msg-4", engine=eng)) is None
    assert eng.joins == []


def test_an_engine_failure_is_soft(monkeypatch):
    monkeypatch.delenv("ORWELL_ZONE_FOLLOWS_PLAYER", raising=False)

    class Boom(FakeEngine):
        async def join_conversation(self, *a, **k):
            raise RuntimeError("down")

    assert run(pm.join_conversation_before_narrator("Hana, hi", "u", "msg-5", engine=Boom())) is None


def test_the_turn_calls_it_once_after_the_move_slots_and_before_the_briefing():
    src = (Path(__file__).resolve().parents[1] / "routes" / "chat_helpers.py").read_text(encoding="utf-8")
    assert src.count("join_conversation_before_narrator(message, user, client_msg_id)") == 1
    i_join = src.index("join_conversation_before_narrator(message, user, client_msg_id)")
    assert src.index("apply_escort(user, _escort, client_msg_id)") < i_join < src.index("_fe_src = front_end_context_sources(incognito=incognito)", i_join)

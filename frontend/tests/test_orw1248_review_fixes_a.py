"""Review fixes on the reading/shadow stack: the judge reads this turn's counters after the row is saved; a private talk is not covered by plain talk; an accept the engine did not bind is not announced."""
import asyncio

from src import orwell_sync_ledger as led
from src import shadow_extract as sx


def test_the_counters_of_the_saved_turn_are_still_readable_by_the_judge():
    led._LAST_DRAINED_COUNTERS["u1"] = {"one-check-found:x": 1}
    led._PENDING_COUNTERS.pop("u1", None)
    assert led.this_turn_counters("u1") == {"one-check-found:x": 1}
    led.note_counter("u1", "judge-slip:board")
    assert led.this_turn_counters("u1")["judge-slip:board"] == 1


def test_a_private_talk_is_covered_only_by_a_private_move(monkeypatch):
    import src.reading_turn as rt
    monkeypatch.setattr(rt, "turn_was_read", lambda o: True)
    monkeypatch.setattr(rt, "take", lambda o: {"proposals": [{"kind": "talk"}]})
    assert sx._reading_kinds("u2") == {"talk"}
    monkeypatch.setattr(rt, "take", lambda o: {"proposals": [{"kind": "move", "private": True}]})
    assert "private-move" in sx._reading_kinds("u2")
    assert sx.REMOVED["talk-alone"][1] == "private-move"


def test_an_accept_the_engine_did_not_bind_is_declined_to_the_narrator(monkeypatch):
    from src import reading_dispose as rd, act_first as af

    class E:
        async def submit_decision(self, *a, **k):
            return {"offerMade": False}
    asyncio.run(rd._dispose_offer_answer({"vote": "accept"}, {"from": {"name": "A"}}, text="yes", user="u3", client_msg_id="c1", engine=E()))
    st = af.take_stash("u3")
    assert "DECLINED" in st["notes"][0] and st["done"] == []


def test_coverage_needs_the_same_houseguest(monkeypatch):
    import src.reading_turn as rt
    monkeypatch.setattr(rt, "turn_was_read", lambda o: True)
    monkeypatch.setattr(rt, "take", lambda o: {"proposals": [{"kind": "confide", "targets": {"ids": ["a"]}}]})
    assert sx.note("u9", "auto-confide", "confide", {"a"}) is False
    assert sx.note("u9", "auto-confide", "confide", {"b"}) is True


def test_the_shadow_setting_is_listed_so_the_admin_route_can_save_it():
    from src.settings import DEFAULT_SETTINGS
    assert "game_shadow_extractors" in DEFAULT_SETTINGS and DEFAULT_SETTINGS["game_shadow_extractors"] is None

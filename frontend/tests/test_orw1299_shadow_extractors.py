"""ORW-1299 (TC-3.11): the shadow mode of the after-reply extractors. Off in production; on, an extractor's engine write is counted and not sent, the removed extractors are measured
by one read-only question, a miss is only a commit the reading did not propose on a turn it read, and the season report gives the rate per extractor. Invented ids only."""
import asyncio
import importlib

import pytest

sx = importlib.import_module("src.shadow_extract")
rt = importlib.import_module("src.reading_turn")
ledger = importlib.import_module("src.orwell_sync_ledger")
report = importlib.import_module("src.orwell_accuracy_report")
oe = importlib.import_module("src.orwell_engine")
U = "shadow-u"


@pytest.fixture(autouse=True)
def _clean(tmp_path, monkeypatch):
    monkeypatch.setattr(ledger, "LEDGER_PATH", tmp_path / "orwell_sync_ledger.json")
    monkeypatch.delenv("ORWELL_SHADOW_EXTRACTORS", raising=False)
    monkeypatch.delenv("ORWELL_DEPLOYMENT", raising=False)
    ledger.clear(U)
    rt.clear()
    yield
    rt.clear()


def _read(*kinds, answer=False):
    props = [{"kind": k} for k in kinds]
    if answer:
        props.append({"kind": "talk", "offerAnswer": "accept"})
    rt.start_turn(U)
    rt._READ_THIS_TURN.add(U)
    rt._STASH[U] = {"msg": "m1", "result": {"proposals": props, "outcome": "read"}, "at": 0}


def _counters():
    return dict(ledger._PENDING_COUNTERS.get(ledger._key(U), {}))


def test_it_follows_the_deployment_unless_set(monkeypatch):
    monkeypatch.delenv("ORWELL_DEPLOYMENT", raising=False)
    assert sx.enabled() is False  # production: off
    monkeypatch.setenv("ORWELL_DEPLOYMENT", "dev")
    assert sx.enabled() is True   # not production: on, with no settings change
    monkeypatch.setenv("ORWELL_SHADOW_EXTRACTORS", "0")
    assert sx.enabled() is False  # an explicit off wins
    monkeypatch.delenv("ORWELL_SHADOW_EXTRACTORS")
    monkeypatch.setenv("ORWELL_DEPLOYMENT", "prod")
    monkeypatch.setenv("ORWELL_SHADOW_EXTRACTORS", "1")
    assert sx.enabled() is True


def test_a_write_in_shadow_is_counted_and_never_sent(monkeypatch):
    async def boom(*a, **k):
        raise AssertionError("the write was sent")
    monkeypatch.setattr(oe, "_post_tool", boom)
    _read("talk")
    with sx.scope(True):
        out = asyncio.run(oe.confide("npc:1", user=U))
    assert out == {"shadow": True, "applied": False}
    assert _counters() == {"shadow-would:auto-confide": 1}
    # outside the scope nothing is intercepted
    assert sx.intercept("confide", {}, U) is None


def test_a_commit_the_reading_also_proposed_is_covered_not_a_miss():
    _read("confide")
    with sx.scope(True):
        sx.intercept("confide", {}, U)
    assert _counters() == {"shadow-covered:auto-confide": 1}


def test_a_turn_the_reading_did_not_read_counts_no_miss():
    rt.start_turn(U)
    with sx.scope(True):
        sx.intercept("exposeSecret", {}, U)
    sx.note_turn(U)
    assert _counters() == {"shadow-unread:auto-expose-secret": 1}


def test_the_removed_extractors_are_measured_by_one_read_only_question():
    _read("promise")
    calls = []

    async def call(**kw):
        calls.append(kw)
        return '{"commits":[{"kind":"move","who":null},{"kind":"promise","who":"npc:2"},{"kind":"offer-answer","who":"npc:2"},{"kind":"nonsense","who":null}]}'
    out = asyncio.run(sx.read_turn(U, "I go to the kitchen and say yes", "They walk.", [{"id": "npc:2", "name": "A houseguest"}], call))
    assert sorted(out) == ["move", "offer-answer"] and len(calls) == 1  # the promise was proposed by the reading too
    assert _counters() == {"shadow-covered:auto-record-promise": 1, "shadow-would:auto-move-player": 1, "shadow-would:auto-answer-deal-offer": 1}


def test_an_offer_answer_the_reading_carried_is_covered():
    _read(answer=True)
    async def call(**kw):
        return '{"commits":[{"kind":"offer-answer","who":"npc:2"}]}'
    assert asyncio.run(sx.read_turn(U, "yes", "x", [{"id": "npc:2", "name": "A houseguest"}], call)) == []


def test_the_season_report_gives_the_rate_per_extractor():
    for i in range(200):
        _read("talk")
        sx.note_turn(U)
        if i < 3:
            with sx.scope(True):
                sx.intercept("tradeSecret", {}, U)
        ledger.record_turn(U, session="s1")
    r = ledger.accuracy_report(U)
    assert r["shadowTurns"] == 200 and r["shadowMiss"]["auto-trade-secret"] == {"turns": 3, "rate": 0.015}
    line = report.format_line(U, "s1", r)
    assert "shadow extractors over 200 read turns: auto-trade-secret 1.5% (3)" in line
    assert any("auto-trade-secret" in m for m in report.missed_targets(r))  # 1.5% is over the 1% gate


def test_a_report_with_no_shadowed_turns_says_nothing_about_it():
    ledger.record_turn(U, session="s1")
    assert "shadow extractors" not in report.format_line(U, "s1", ledger.accuracy_report(U))


def test_an_explicit_setting_wins_over_the_deployment(monkeypatch):
    """ORW-1629: `game_shadow_extractors` true or false decides, whatever the deployment says (the env flag unset)."""
    from src import settings as st
    monkeypatch.delenv("ORWELL_SHADOW_EXTRACTORS", raising=False)
    real = st.get_setting
    for deployment, value in (("prod", True), ("dev", False)):
        monkeypatch.setenv("ORWELL_DEPLOYMENT", deployment)
        monkeypatch.setattr(st, "get_setting", lambda k, d=None, v=value: v if k == "game_shadow_extractors" else real(k, d))
        assert sx.enabled() is value


def test_a_reading_that_is_gone_is_no_reading_not_an_empty_one(monkeypatch):
    import src.reading_turn as rt
    monkeypatch.setattr(rt, "turn_was_read", lambda o: True)
    monkeypatch.setattr(rt, "take", lambda o: None)
    assert sx._reading_kinds("u-gone") is None
    assert sx.note("u-gone", "auto-confide", "confide") is False  # counted as unread, never as a miss


def test_a_shadowed_alliance_is_one_counted_attempt_not_three(monkeypatch):
    """ORW-1629: the intercepted write answers `shadow`, which the belt's fallbacks (inviter, form) used to read as a decline, so one alliance counted up to three times."""
    from src import agent_loop as al
    import src.reading_turn as rt
    from src import orwell_sync_ledger as led

    async def state(user=None, timeout=None):
        return {"alliancePitches": [{"id": "p1", "name": "The Group", "members": [{"name": "A"}]}]}

    async def llm(**k):
        return '{"join":"p1","invited_by":"npc:1","form":{"name":"G","members":["npc:1","npc:2"]}}'

    monkeypatch.setattr(oe, "get_game_state", state)
    monkeypatch.setattr(al, "_belt_llm", llm)
    monkeypatch.setattr(al, "_reading_decided", lambda *a, **k: False)
    monkeypatch.setattr(rt, "turn_was_read", lambda o: True)
    monkeypatch.setattr(rt, "take", lambda o: {"proposals": [{"kind": "talk"}]})
    led._PENDING_COUNTERS.pop(led._key("u-ally"), None)
    house = [{"id": "npc:1", "name": "A"}, {"id": "npc:2", "name": "B"}]
    with sx.scope(True):
        asyncio.run(al._auto_alliance("They agree to be an alliance.", "I'm in, an alliance of us", house, "u", "m", {}, "u-ally"))
    assert led.peek_counters("u-ally").get("shadow-would:auto-alliance") == 1

def test_alliance_and_claim_commit_are_reported_but_not_gated():
    from src import orwell_accuracy_report as rep
    r = {"shadowMiss": {"auto-alliance": {"turns": 5, "rate": 0.5}, "claim-commit:confide": {"turns": 4, "rate": 0.4}, "auto-confide": {"turns": 2, "rate": 0.2}}}
    lines = rep.missed_targets(r)
    text = " ".join(lines)
    assert "auto-confide" in text and "auto-alliance" not in text and "claim-commit" not in text


def test_a_reply_without_a_commits_list_is_a_failed_read(monkeypatch):
    import src.reading_turn as rt
    from src import orwell_sync_ledger as led
    monkeypatch.setattr(rt, "turn_was_read", lambda o: True)
    monkeypatch.setattr(rt, "take", lambda o: {"proposals": []})

    async def call(**k):
        return "{}"
    led._PENDING_COUNTERS.pop(led._key("u-empty"), None)
    assert asyncio.run(sx.read_turn("u-empty", "yes", "x", [{"id": "npc:2", "name": "A houseguest"}], call)) == []
    assert led.peek_counters("u-empty").get("shadow-read-failed") == 1

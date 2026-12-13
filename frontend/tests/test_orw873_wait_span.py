"""ORW-873: a 150-minute wait was narrated as "half an hour". The narrator is now told the engine's span words first ("two and a half hours", from the engine's one `spanWords` helper),
and when a wait turn's reply still names a different span, the FE logs what the wait steer said (telemetry only; the reply is never edited). Roles only."""
import asyncio
import logging

from routes import chat_helpers as ch
from src import orwell_engine


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_the_steer_leads_with_the_engines_words_not_the_minute_count():
    steer = ch._hang_out_steer({"ok": True, "stopReason": "max-beats", "minutes": 150, "spanWords": "two and a half hours"})
    assert "About two and a half hours passed (150 in-game minutes)" in steer
    assert steer.index("two and a half hours") < steer.index("150")
    assert "About 150 in-game minutes passed" not in steer  # the old wording, which a reply shrank to "half an hour"


def test_no_words_from_the_engine_keeps_the_minutes():
    assert "About 20 in-game minutes passed." in ch._hang_out_steer({"ok": True, "stopReason": "max-beats", "minutes": 20})


def test_a_named_span_that_is_not_the_engines_is_found():
    assert ch._wait_span_mismatch("Half an hour slips by on the couch.", 150) == 30
    assert ch._wait_span_mismatch("Two and a half hours slip by on the couch.", 150) is None
    assert ch._wait_span_mismatch("The afternoon slips by on the couch.", 150) is None  # no span named
    assert ch._wait_span_mismatch("About 45 minutes pass.", 45) is None


def _arm_wait(monkeypatch, user, minutes, words):
    async def fake(expected_beat_seq=None, max_beats=None, user=None, **_kw):
        return {"ok": True, "stopReason": "max-beats", "minutes": minutes, "spanWords": words, "beats": 6, "beatSeq": 3}
    monkeypatch.setattr(orwell_engine, "hang_out", fake)
    ch._HANGOUT_STEER.clear()
    assert _run(ch.maybe_hang_out(user, {"started": True}, "I hang out by the pool for two and a half hours")) is True
    assert ch._HANGOUT_MINUTES[ch._runway_key(user)] == minutes
    # the framing consumes the steer; the same pair is what the post-turn check reads back
    steer = ch._HANGOUT_STEER.pop(ch._runway_key(user))
    ch._HANGOUT_MINUTES.pop(ch._runway_key(user))
    ch._TURN_WAIT_TOLD[ch._runway_key(user)] = (minutes, steer)
    return steer


def test_a_reply_naming_another_span_logs_the_steer(monkeypatch, caplog):
    steer = _arm_wait(monkeypatch, "u873a", 150, "two and a half hours")
    counted = []
    monkeypatch.setattr(ch, "_note_counter", lambda user, name, n=1: counted.append((user, name, n)))
    with caplog.at_level(logging.WARNING, logger=ch.logger.name):
        ch.record_post_turn_wait_span_check("u873a", "Half an hour drifts past by the pool before anyone speaks.")
    hit = [r.getMessage() for r in caplog.records if "ORW-873 wait span mismatch" in r.getMessage()]
    assert hit and "engine_minutes=150" in hit[0] and "reply_named_minutes=30" in hit[0] and "two and a half hours" in hit[0]
    assert steer[:40] in hit[0]
    assert counted == [("u873a", "wait-span-mismatch", 1)]
    assert ch._runway_key("u873a") not in ch._TURN_WAIT_TOLD  # read once


def test_a_reply_with_the_right_span_logs_nothing(monkeypatch, caplog):
    _arm_wait(monkeypatch, "u873b", 150, "two and a half hours")
    with caplog.at_level(logging.WARNING, logger=ch.logger.name):
        ch.record_post_turn_wait_span_check("u873b", "Two and a half hours drift past by the pool.")
    assert not [r for r in caplog.records if "ORW-873" in r.getMessage()]


def test_no_wait_this_turn_logs_nothing(caplog):
    ch._TURN_WAIT_TOLD.pop(ch._runway_key("u873c"), None)
    with caplog.at_level(logging.WARNING, logger=ch.logger.name):
        ch.record_post_turn_wait_span_check("u873c", "Half an hour drifts past.")
    assert not [r for r in caplog.records if "ORW-873" in r.getMessage()]

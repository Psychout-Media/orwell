"""ORW-1218: the 'reconciled a stale-beat 409' log line names the caller and both beat numbers (diagnosis only; behaviour unchanged). Roles only."""
import asyncio
import importlib
import logging

oe = importlib.import_module("src.orwell_engine")
ch = importlib.import_module("routes.chat_helpers")


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


def _exc(seq):
    return oe.EngineToolError("board moved", status=409, code="stale-beat", beat_seq=seq, board={})


def _noop_capture(monkeypatch):
    async def _noop(*a, **k):
        return None
    monkeypatch.setattr(ch, "_capture_beat_signature", _noop)


def test_log_line_carries_caller_sent_and_current_beat(monkeypatch, caplog):
    _noop_capture(monkeypatch)
    ch._LAST_BEAT_SEQ.clear()
    ch._refresh_beat_seq("o1218u", {"beatSeq": 39})
    with caplog.at_level(logging.INFO, logger=ch.logger.name):
        _run(ch._handle_stale_beat("o1218u", _exc(43), caller="drain_deferred_folds"))
    line = next(r.getMessage() for r in caplog.records if "reconciled a stale-beat 409" in r.getMessage())
    assert "caller=drain_deferred_folds" in line
    assert "sent=39" in line and "current=43" in line


def test_log_line_without_a_caller_still_logs_and_adopts_the_beat(monkeypatch, caplog):
    _noop_capture(monkeypatch)
    ch._LAST_BEAT_SEQ.clear()
    with caplog.at_level(logging.INFO, logger=ch.logger.name):
        _run(ch._handle_stale_beat("o1218v", _exc(7)))
    line = next(r.getMessage() for r in caplog.records if "reconciled a stale-beat 409" in r.getMessage())
    assert "caller=unknown" in line and "current=7" in line
    assert ch.last_beat_seq("o1218v") == 7

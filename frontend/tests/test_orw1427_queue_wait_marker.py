"""ORW-1427 - a game turn queued behind a run that does not end names itself in the log.

`agent_runs.start(queue=True)` chains a turn behind the in-flight run with no deadline. The marker `[agent-run] QUEUE-WAIT` is logged ONCE, with the run id, when the wait passes
QUEUE_WAIT_MARK_SECONDS while the predecessor is still running; a short wait logs no marker; the wait itself is unchanged (the chained turn still runs to completion after the predecessor).
"""
import asyncio
import importlib
import logging

agent_runs = importlib.import_module("src.agent_runs")


def _run(coro):
    try:
        loop = asyncio.get_event_loop()
        if loop.is_closed():
            raise RuntimeError
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(coro)


async def _gen(label, events, delay):
    await asyncio.sleep(delay)
    events.append(label)
    yield f"data: {label}\n\n"


def _chain(sid, first_delay):
    async def main():
        events = []
        a = agent_runs.start(sid, _gen("A", events, first_delay))
        await asyncio.sleep(0.01)
        b = agent_runs.start(sid, _gen("B", events, 0.01), queue=True)
        await asyncio.gather(a.task, b.task, return_exceptions=True)
        return events, b.run_id
    return _run(main())


def test_a_long_wait_logs_one_marker_with_the_run_id_and_still_completes(monkeypatch, caplog):
    monkeypatch.setattr(agent_runs, "QUEUE_WAIT_MARK_SECONDS", 0.05)
    with caplog.at_level(logging.WARNING, logger=agent_runs.logger.name):
        events, rid = _chain("s-mark-long", 0.3)
    marks = [r.getMessage() for r in caplog.records if "QUEUE-WAIT" in r.getMessage()]
    assert len(marks) == 1 and rid in marks[0]
    assert events == ["A", "B"], "no deadline was added: B still runs after A, in order"


def test_a_short_wait_logs_no_marker(monkeypatch, caplog):
    monkeypatch.setattr(agent_runs, "QUEUE_WAIT_MARK_SECONDS", 5.0)
    with caplog.at_level(logging.WARNING, logger=agent_runs.logger.name):
        events, _ = _chain("s-mark-short", 0.05)
    assert not [r for r in caplog.records if "QUEUE-WAIT" in r.getMessage()]
    assert events == ["A", "B"]


def test_a_started_run_with_no_event_logs_one_no_event_marker(monkeypatch, caplog):
    monkeypatch.setattr(agent_runs, "QUEUE_WAIT_MARK_SECONDS", 0.05)

    async def main():
        a = agent_runs.start("s-noevent", _gen("A", [], 0.3))
        await asyncio.gather(a.task, return_exceptions=True)
        return a.run_id
    with caplog.at_level(logging.WARNING, logger=agent_runs.logger.name):
        rid = _run(main())
    marks = [r.getMessage() for r in caplog.records if "NO-EVENT" in r.getMessage()]
    assert len(marks) == 1 and rid in marks[0]


def test_a_run_whose_first_event_is_prompt_logs_no_no_event_marker(monkeypatch, caplog):
    monkeypatch.setattr(agent_runs, "QUEUE_WAIT_MARK_SECONDS", 5.0)

    async def main():
        a = agent_runs.start("s-noevent-fast", _gen("A", [], 0.01))
        await asyncio.gather(a.task, return_exceptions=True)
    with caplog.at_level(logging.WARNING, logger=agent_runs.logger.name):
        _run(main())
    assert not [r for r in caplog.records if "NO-EVENT" in r.getMessage()]

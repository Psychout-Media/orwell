"""ORW-1379: Stop names a run, and the socket's end-of-run signal names the run that ended. Real `agent_runs`, no model."""
import asyncio

from src import agent_runs


async def _held(release, log, name):
    log.append(name + ":began")
    yield 'data: {"delta": "x"}\n\n'
    await release.wait()
    yield "data: [DONE]\n\n"


def _run(coro):
    return asyncio.run(coro)


def test_stop_by_run_id_stops_only_that_run():
    async def go():
        log, one, two = [], asyncio.Event(), asyncio.Event()
        first = agent_runs.start("orw1379-a", _held(one, log, "first"), queue=True)
        await asyncio.sleep(0.01)
        second = agent_runs.start("orw1379-a", _held(two, log, "second"), queue=True)
        await asyncio.sleep(0.01)
        # the earlier run is stopped by name although a later one is queued behind it
        assert agent_runs.stop("orw1379-a", first.run_id) is True
        await asyncio.sleep(0.01)
        assert first.status == "stopped" and second.status == "running"
        assert log == ["first:began", "second:began"]
        # a run that already ended, or an unknown one, stops nothing
        assert agent_runs.stop("orw1379-a", first.run_id) is False
        assert agent_runs.stop("orw1379-a", "no-such-run") is False
        assert second.status == "running"
        two.set()
        await second.task
        assert second.status == "done"
    _run(go())


def test_stopping_a_queued_run_never_runs_it_and_leaves_the_one_ahead():
    async def go():
        log, one, two = [], asyncio.Event(), asyncio.Event()
        first = agent_runs.start("orw1379-b", _held(one, log, "first"), queue=True)
        await asyncio.sleep(0.01)
        second = agent_runs.start("orw1379-b", _held(two, log, "second"), queue=True)

        async def tail():
            return [ev async for ev in agent_runs.subscribe("orw1379-b", run=second)]
        waiting = asyncio.create_task(tail())
        await asyncio.sleep(0.01)
        assert agent_runs.is_queued("orw1379-b", second.run_id)
        assert agent_runs.stop("orw1379-b", second.run_id) is True
        assert await asyncio.wait_for(waiting, 1) == ["data: [DONE]\n\n"], "its subscribers learn at once that it ended"
        assert first.status == "running" and agent_runs.is_active("orw1379-b")
        third = agent_runs.start("orw1379-b", _held(two, log, "third"), queue=True)
        two.set()
        await asyncio.sleep(0.01)
        assert log == ["first:began"], "the stopped turn never ran, and the next one still waits for the first"
        one.set()
        await asyncio.wait_for(third.task, 1)
        assert log == ["first:began", "third:began"]
        assert not agent_runs.is_active("orw1379-b")
    _run(go())


def test_stop_without_a_run_id_stops_the_newest():
    async def go():
        log, gate = [], asyncio.Event()
        run = agent_runs.start("orw1379-c", _held(gate, log, "only"))
        await asyncio.sleep(0.01)
        assert not agent_runs.is_queued("orw1379-c")
        assert agent_runs.stop("orw1379-c") is True
        await asyncio.sleep(0.01)
        assert run.status == "stopped" and run.buffer[-1] == "data: [DONE]\n\n"
        assert agent_runs.stop("orw1379-c") is False
    _run(go())

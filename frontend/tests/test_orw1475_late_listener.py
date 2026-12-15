"""ORW-1475: a standby front end takes the public port from the live one with no refused connection.
Two REAL front ends (orwell_serve.py): A is live on the public port, B waits in standby on a private port. A client opens a NEW connection every few milliseconds the whole time.
B is promoted. Asserts: zero failed requests, B answers afterwards, A has exited, and prints the longest wait any request saw."""
import tempfile
from pathlib import Path
import inspect
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request

import pytest

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_the_protocol_factory_matches_what_uvicorn_passes_its_own_listeners():
    """If a uvicorn upgrade changes how Server.startup builds its protocol, the late listener must change with it: this fails first."""
    from uvicorn.server import Server
    src = inspect.getsource(Server.startup)
    assert "config.http_protocol_class(" in src
    for part in ("config=config", "server_state=self.server_state", "app_state=self.lifespan.state", "_loop=_loop"):
        assert part in src, part
    sys.path.insert(0, FRONTEND)
    import orwell_serve
    assert inspect.signature(orwell_serve.make_protocol_factory).parameters.keys() == {"server"}


from _ports import free_port as _free_port  # ORW-1606: a held port, not a probe that is closed before the child binds


def _get(url, timeout=5):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.status, r.read().decode()


def _boot(tmp, name, port, standby, hdir, data, run, infl):
    env = dict(os.environ, ORWELL_GAME_BUILD="1", AUTH_ENABLED="false", LOCALHOST_BYPASS="true", ORWELL_ENGINE_MCP_URL="http://127.0.0.1:1",
               DATABASE_URL="sqlite:///" + str(tmp / "app.db"), ORWELL_DATA_DIR_FE=str(data), ORWELL_INFLIGHT_DIR=str(infl), ORWELL_RUN_DIR=str(run),
               ORWELL_FE_INSTANCE=name, ORWELL_FE_HANDOVER_DIR=str(hdir), ORWELL_FE_STANDBY=("1" if standby else "0"))
    log = tmp / f"{name}.log"
    p = subprocess.Popen([sys.executable, "orwell_serve.py", "app:app", "--host", "127.0.0.1", "--port", str(port), "--timeout-graceful-shutdown", "5"],
                         cwd=FRONTEND, env=env, stdout=open(log, "w"), stderr=subprocess.STDOUT)
    return p, log


def _wait_state(port, pred, secs, procs=()):
    end = time.time() + secs
    last = None
    while time.time() < end:
        for pr in procs:
            assert pr.poll() is None, "a front end exited early"
        try:
            code, body = _get(f"http://127.0.0.1:{port}/api/admin/fe-state", 3)
            last = json.loads(body)
            if pred(last):
                return last
        except Exception:
            pass
        time.sleep(0.1)
    raise AssertionError(f"state never matched; last={last}")


@pytest.fixture
def keep_sigterm_handler():
    """Retiring a Handover swaps the process's SIGTERM handler (and the closed loop drops it): put back what was there, e.g. the cleanup handler tests/conftest.py installs."""
    import signal
    prev = signal.getsignal(signal.SIGTERM)
    yield
    signal.signal(signal.SIGTERM, prev)


def test_a_retiring_front_end_does_not_reset_a_connection_it_accepted_but_has_not_read_yet(monkeypatch, keep_sigterm_handler):
    """ORW-1595: on a loaded box a connection accepted just before the live front end stopped accepting could still have its request unread when the grace moment ended. uvicorn's shutdown
    closes such a connection at once (unread bytes in the buffer => the client sees a reset). The retiring side now waits for it. Here the request is sent only AFTER the grace moment."""
    import asyncio
    import uvicorn
    sys.path.insert(0, FRONTEND)
    import orwell_serve
    from src import fe_standby, turn_inflight
    monkeypatch.setattr(turn_inflight, "_retired", False)       # retire() flips these process-wide; monkeypatch puts them back
    monkeypatch.setattr(fe_standby.STATE, "retired", False)

    async def app(scope, receive, send):
        if scope["type"] == "lifespan":
            while True:
                msg = await receive()
                await send({"type": msg["type"] + ".complete"})
                if msg["type"] == "lifespan.shutdown":
                    return
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-length", b"2")]})
        await send({"type": "http.response.body", "body": b"ok"})

    async def scenario():
        pub = socket.socket()
        pub.bind(("127.0.0.1", 0))
        pub.listen(16)
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", lifespan="on"))
        serving = asyncio.create_task(server.serve(sockets=[pub]))
        while not server.started:
            await asyncio.sleep(0.01)
        hdir = tempfile.mkdtemp(prefix="h-")
        handover = orwell_serve.Handover(server, pub, os.path.join(hdir, "x.sock"), retire_grace_s=0.3)
        await handover.start()
        reader, writer = await asyncio.open_connection("127.0.0.1", pub.getsockname()[1])   # accepted by the server, no request sent yet
        while not server.server_state.connections:
            await asyncio.sleep(0.01)
        await handover.retire()
        await asyncio.sleep(0.6)                         # past the grace moment: the old code has shut the connection by now
        writer.write(b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
        await writer.drain()
        data = await asyncio.wait_for(reader.read(-1), 10)
        writer.close()
        await asyncio.wait_for(serving, 20)
        return data

    data = asyncio.run(scenario())
    assert data.startswith(b"HTTP/1.1 200"), data[:80]


def test_a_connection_the_last_accept_batch_took_is_served_when_the_retire_lands_before_its_transport_is_built(monkeypatch, keep_sigterm_handler):
    """ORW-1595, the cause #4309 did not reach (main CI 12-15, a reset 1.19 s into a request during the hand-over). asyncio's accept handler takes a
    connection off the kernel queue and only SCHEDULES the task that builds its transport; that task calls Server._attach(), which asserts the
    server is still open. A retire that closed the servers in between made _attach fail, asyncio swallowed the error, and the accepted socket was
    dropped unserved: uvicorn never saw it (so the settle wait could not either), and the client got a reset. Here the retire's synchronous part
    runs right after the accept batch, in the same loop step, which is exactly that window; no timing is involved."""
    import asyncio
    import uvicorn
    sys.path.insert(0, FRONTEND)
    import orwell_serve
    from src import fe_standby, turn_inflight
    monkeypatch.setattr(turn_inflight, "_retired", False)
    monkeypatch.setattr(fe_standby.STATE, "retired", False)

    async def app(scope, receive, send):
        if scope["type"] == "lifespan":
            while True:
                msg = await receive()
                await send({"type": msg["type"] + ".complete"})
                if msg["type"] == "lifespan.shutdown":
                    return
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-length", b"2")]})
        await send({"type": "http.response.body", "body": b"ok"})

    async def scenario():
        loop = asyncio.get_running_loop()
        pub = socket.socket()
        pub.bind(("127.0.0.1", 0))
        pub.listen(16)
        holder = {}
        accept = loop._accept_connection

        def accept_then_retire(protocol_factory, sock, *rest, **kw):
            accept(protocol_factory, sock, *rest, **kw)      # takes the waiting connection and schedules its transport task
            if sock.getsockname() == pub.getsockname() and "retire" not in holder and "handover" in holder:
                holder["retire"] = asyncio.Task(holder["handover"].retire(), loop=loop, eager_start=True)   # the retire lands in this same step
        loop._accept_connection = accept_then_retire          # looked up when a listener starts, so set before serve()

        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", lifespan="on"))
        serving = asyncio.create_task(server.serve(sockets=[pub]))
        while not server.started:
            await asyncio.sleep(0.01)
        hdir = tempfile.mkdtemp(prefix="h-")
        handover = orwell_serve.Handover(server, pub, os.path.join(hdir, "x.sock"), retire_grace_s=0.3)
        await handover.start()
        holder["handover"] = handover
        reader, writer = await asyncio.open_connection("127.0.0.1", pub.getsockname()[1])
        writer.write(b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
        await writer.drain()
        try:
            data = await asyncio.wait_for(reader.read(-1), 10)
        except (ConnectionResetError, asyncio.TimeoutError) as exc:
            data = repr(exc).encode()
        writer.close()
        assert "retire" in holder, "the retire never ran in the accept step"
        await holder["retire"]
        await asyncio.wait_for(serving, 20)
        return data

    data = asyncio.run(scenario())
    assert data.startswith(b"HTTP/1.1 200"), data[:120]


def test_a_sigterm_that_arrives_while_a_retiring_front_end_settles_is_held_past_the_grace_while_a_connection_waits_to_be_read(monkeypatch, keep_sigterm_handler):
    """ORW-1595: the switch sends SIGTERM as soon as the successor holds the port; uvicorn would begin shutdown at once and cut the settle wait short."""
    import asyncio
    import signal
    import uvicorn
    sys.path.insert(0, FRONTEND)
    import orwell_serve
    from src import fe_standby, turn_inflight
    monkeypatch.setattr(turn_inflight, "_retired", False)
    monkeypatch.setattr(fe_standby.STATE, "retired", False)

    async def app(scope, receive, send):
        if scope["type"] == "lifespan":
            while True:
                msg = await receive()
                await send({"type": msg["type"] + ".complete"})
                if msg["type"] == "lifespan.shutdown":
                    return
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-length", b"2")]})
        await send({"type": "http.response.body", "body": b"ok"})

    async def scenario():
        pub = socket.socket()
        pub.bind(("127.0.0.1", 0))
        pub.listen(16)
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", lifespan="on"))
        serving = asyncio.create_task(server.serve(sockets=[pub]))
        while not server.started:
            await asyncio.sleep(0.01)
        handover = orwell_serve.Handover(server, pub, os.path.join(tempfile.mkdtemp(prefix="h-"), "x.sock"), retire_grace_s=0.5)
        reader, writer = await asyncio.open_connection("127.0.0.1", pub.getsockname()[1])   # accepted, request not sent yet
        while not server.server_state.connections:
            await asyncio.sleep(0.01)
        await handover.retire()
        os.kill(os.getpid(), signal.SIGTERM)
        await asyncio.sleep(0.8)                         # past the 0.5s grace: only the unread connection keeps the wait going
        held = not server.should_exit
        writer.write(b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
        await writer.drain()
        data = await asyncio.wait_for(reader.read(-1), 10)
        writer.close()
        await asyncio.wait_for(serving, 20)
        return held, server.should_exit, data

    held, after, data = asyncio.run(scenario())
    assert held and after and data.startswith(b"HTTP/1.1 200"), data[:80]


def test_a_promoted_standby_takes_the_public_port_with_no_failed_request(tmp_path):
    for d in ("data", "run", "infl"):
        (tmp_path / d).mkdir()
    data, run, infl = (tmp_path / d for d in ("data", "run", "infl"))
    hdir = Path(tempfile.mkdtemp(prefix="h-"))  # a unix socket path has a short system limit, and pytest's own folder can be past it
    pub, priv = _free_port(), _free_port()
    a, alog = _boot(tmp_path, "blue", pub, False, hdir, data, run, infl)
    b = None
    try:
        _wait_state(pub, lambda s: s["instance"] == "blue" and not s["standby"], 120, [a])
        b, blog = _boot(tmp_path, "green", priv, True, hdir, data, run, infl)
        _wait_state(priv, lambda s: s["standby"] and s["instance"] == "green", 120, [a, b])
        assert (hdir / "blue.sock").exists() and (hdir / "live").read_text().strip() == "blue"

        results = []          # (ok, seconds, who)
        stop = threading.Event()

        def hammer():
            while not stop.is_set():
                t0 = time.monotonic()
                try:
                    code, _ = _get(f"http://127.0.0.1:{pub}/api/version", 10)
                    results.append((code == 200, time.monotonic() - t0))
                except Exception as exc:  # a refused or reset connection is exactly what must never happen
                    results.append((False, time.monotonic() - t0, repr(exc)))
                time.sleep(0.003)
        th = threading.Thread(target=hammer, daemon=True)
        th.start()
        time.sleep(0.5)
        (run / "promote-green").write_text("")
        st = _wait_state(priv, lambda s: s["activated"] and s["tookPublic"], 60, [a, b])
        t_switch = time.monotonic()
        time.sleep(1.0)
        end = time.monotonic() + 30
        while len(results) <= 100 and time.monotonic() < end:  # a loaded box sends them slower: keep asking until there is enough traffic to judge
            time.sleep(0.05)
        stop.set()
        th.join(5)
        assert st["failed"] is None
        failed = [r for r in results if not r[0]]
        assert not failed, failed[:3]
        assert len(results) > 100, len(results)
        longest = max(r[1] for r in results)
        print(f"\nORW-1475 late-listener hand-over: {len(results)} requests during the switch, 0 failed, longest wait {longest * 1000:.0f} ms")
        assert longest < 5.0, longest      # the target is under 5 s; a box at load 20 has been seen at 1.8 s, an idle one at 0.1 s
        # the old front end stopped accepting and exits by itself; the new one answers on the public port
        deadline = time.time() + 20
        while time.time() < deadline and a.poll() is None:
            time.sleep(0.1)
        assert a.poll() is not None, "the retired front end did not exit"
        assert _wait_state(pub, lambda s: s["instance"] == "green" and s["promoted"], 10)["tookPublic"] is True
        del t_switch
        # and again: the front end that took over is now the live one and can be replaced the same way (a second update)
        assert (hdir / "live").read_text().strip() == "green" and (hdir / "green.sock").exists()
        priv2 = _free_port()
        c, clog = _boot(tmp_path, "blue2", priv2, True, hdir, data, run, infl)
        procs2 = [c]
        try:
            _wait_state(priv2, lambda s: s["standby"] and s["instance"] == "blue2", 120, [b, c])
            results.clear()
            stop.clear()
            th = threading.Thread(target=hammer, daemon=True)
            th.start()
            time.sleep(0.3)
            (run / "promote-blue2").write_text("")
            _wait_state(priv2, lambda s: s["activated"] and s["tookPublic"], 60, [b, c])
            time.sleep(0.7)
            stop.set()
            th.join(5)
            failed2 = [r for r in results if not r[0]]
            assert not failed2, failed2[:3]
            deadline = time.time() + 20
            while time.time() < deadline and b.poll() is None:
                time.sleep(0.1)
            assert b.poll() is not None, "the second retired front end did not exit"
            assert _wait_state(pub, lambda s: s["instance"] == "blue2" and s["promoted"], 10)["tookPublic"] is True
            print(f"ORW-1475 second hand-over: {len(results)} requests, 0 failed, longest wait {max(r[1] for r in results) * 1000:.0f} ms")
        finally:
            for pr in procs2:
                if pr.poll() is None:
                    pr.terminate()
                    try:
                        pr.wait(20)
                    except subprocess.TimeoutExpired:
                        pr.kill()
    finally:
        for pr in (a, b):
            if pr is not None and pr.poll() is None:
                pr.terminate()
                try:
                    pr.wait(20)
                except subprocess.TimeoutExpired:
                    pr.kill()

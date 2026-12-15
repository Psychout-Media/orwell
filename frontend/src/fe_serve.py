"""ORW-1475: the launcher (run through frontend/orwell_serve.py, a thin entry point; the code lives here under src/) that lets a new front end take the public port from the one it replaces, with no refused connection.

Run in place of `uvicorn app:app ...`, with the same flags that matter (see deploy/systemd/orwell-frontend.service). It binds the public socket itself and serves it exactly as uvicorn would.
Two extra things, both off unless ORWELL_FE_HANDOVER_DIR is set:

  * the LIVE front end answers a unix socket (<dir>/<instance>.sock): "GIVE" hands a duplicate of the public listening socket to a successor (SCM_RIGHTS), "RETIRE" makes it stop
    accepting and then exit gracefully. The kernel keeps the listen queue: a connection that arrives while the successor takes over waits in it and is accepted by whichever side is accepting.
  * a STANDBY front end (ORWELL_FE_STANDBY=1) serves a private port while it waits. When it is promoted (src/fe_standby.py: the promote flag) and its start-up work has run, it asks the live one
    for the public socket, starts accepting on it as well, then tells the live one to RETIRE.

The late listener uses uvicorn's own protocol factory (the same arguments Server.startup passes); tests/test_orw1475_late_listener.py fails if a uvicorn upgrade changes them.
No secrets are read or written; the hand-over socket is created 0600 in a directory the service user owns.
"""
import argparse
import asyncio
import functools
import logging
import os
import socket
import sys
import time
from typing import List, Optional

logger = logging.getLogger("orwell.serve")


def _public_socket(host: str, port: int, backlog: int) -> socket.socket:
    fam = socket.AF_INET6 if ":" in host else socket.AF_INET
    s = socket.socket(fam, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind((host, port))
    s.listen(backlog)
    s.set_inheritable(True)
    return s


def make_protocol_factory(server):
    """The factory uvicorn's Server.startup builds for its own listeners (uvicorn 0.49), for a listener added after start-up."""
    config = server.config

    def create_protocol(_loop: Optional[asyncio.AbstractEventLoop] = None) -> asyncio.Protocol:
        return config.http_protocol_class(config=config, server_state=server.server_state, app_state=server.lifespan.state, _loop=_loop)
    return create_protocol


async def add_listener(server, sock: socket.socket):
    """Start accepting on `sock` in an already-running uvicorn Server."""
    loop = asyncio.get_running_loop()
    srv = await loop.create_server(make_protocol_factory(server), sock=sock, ssl=server.config.ssl, backlog=server.config.backlog)
    server.servers.append(srv)
    return srv


class Handover:
    """The live side: gives the public listener away and retires on request."""

    def __init__(self, server, public: socket.socket, path: str, *, retire_grace_s: float = 1.0, settle_max_s: float = 5.0) -> None:
        self.server, self.public, self.path, self.retire_grace_s, self.settle_max_s = server, public, path, retire_grace_s, settle_max_s
        self._unix: Optional[asyncio.AbstractServer] = None
        self.retired = False
        self._exit_task: Optional[asyncio.Task] = None

    async def start(self) -> None:
        try:
            os.unlink(self.path)
        except FileNotFoundError:
            pass
        self._unix = await asyncio.start_unix_server(self._handle, path=self.path)
        os.chmod(self.path, 0o600)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                line = (await reader.readline()).strip()
                if not line:
                    return
                if line == b"GIVE":
                    # a duplicate of the listening descriptor, sent as ancillary data on the connection's own socket
                    # (asyncio's TransportSocket has no sendmsg: send through a plain socket object over a duplicate of the connection's descriptor)
                    tsock = writer.get_extra_info("socket")
                    plain = socket.socket(fileno=os.dup(tsock.fileno()))
                    try:
                        socket.send_fds(plain, [b"FD"], [self.public.fileno()])
                    finally:
                        plain.close()
                elif line == b"RETIRE":
                    await self.retire()
                    writer.write(b"OK\n")
                    await writer.drain()
                    return
                else:
                    writer.write(b"ERR\n")
                    await writer.drain()
        finally:
            writer.close()

    async def retire(self) -> None:
        """Stop accepting (the listen queue stays with whoever else holds the socket), then exit gracefully once the connections already open have had a moment."""
        if self.retired:
            return
        self.retired = True
        from src import fe_standby, turn_inflight
        turn_inflight.retire()   # a turn sent over a socket this process still holds is refused as held, and the page re-sends it to the successor
        fe_standby.STATE.retired = True
        self._defer_term()     # before the first await below: a SIGTERM from the switch can arrive in that step
        servers = list(self.server.servers)
        loop = asyncio.get_running_loop()
        # Stop accepting FIRST, and close the servers only after one loop step (ORW-1595). asyncio's accept handler takes a batch of connections
        # off the kernel queue and only schedules the task that builds each one's transport; that task calls Server._attach(), which asserts the
        # server is still open. Closing the servers before it runs made _attach fail: asyncio swallows that, the accepted socket never reaches
        # uvicorn (so the settle wait below cannot see it either), and the client gets a reset once it is dropped. With the readers removed no
        # new connection is taken, and every transport task already scheduled runs before this coroutine resumes (FIFO), so each attaches.
        for s in servers:
            for ts in (s.sockets or ()):
                loop.remove_reader(ts.fileno())
        await asyncio.sleep(0)
        for s in servers:
            s.close()          # stops THIS process accepting for good; the shared listen queue is untouched
        logger.info("[serve] retired: no longer accepting; exiting after at least %.1fs (longer while a connection waits to be read, up to %.1fs more)", self.retire_grace_s, self.settle_max_s)
        self._exit_task = asyncio.get_running_loop().create_task(self._exit_when_settled())

    def _defer_term(self) -> None:
        """The switch sends SIGTERM to the retiring process as soon as the successor holds the port; uvicorn would start shutdown on it at once, before `_exit_when_settled` has run. Hold a SIGTERM that arrives during the settle wait: the wait is bounded (grace + settle_max_s), then the exit goes ahead."""
        import signal
        loop = asyncio.get_running_loop()

        def on_term() -> None:
            if self._exit_task is None or not self._exit_task.done():   # None: retire() has not reached the settle wait yet
                logger.info("[serve] SIGTERM held until the retiring settle wait ends")
                return          # _exit_when_settled sets should_exit when the wait is over
            self.server.handle_exit(signal.SIGTERM, None)
        try:
            loop.add_signal_handler(signal.SIGTERM, on_term)
        except (NotImplementedError, RuntimeError, ValueError):
            pass                # not the main thread / no signal support: the settle wait still runs, SIGTERM just is not held

    def _unanswered(self) -> int:
        """HTTP connections this process accepted but has not yet read a request line from (uvicorn leaves `cycle` None until then). Closing one while its request sits unread in the socket buffer resets it."""
        return sum(1 for c in list(self.server.server_state.connections) if getattr(c, "cycle", 1) is None)

    async def _exit_when_settled(self) -> None:
        """Exit after the grace moment, but not while a connection accepted just before we stopped accepting still waits to be read: uvicorn's shutdown closes such a connection at once, and the client sees a reset (the ORW-1595 flake on a loaded box)."""
        started = time.monotonic()
        await asyncio.sleep(self.retire_grace_s)
        deadline = time.monotonic() + self.settle_max_s
        while self._unanswered() and time.monotonic() < deadline:
            await asyncio.sleep(0.02)
        self.server.should_exit = True
        logger.info("[serve] exit requested after %.1fs", time.monotonic() - started)


async def take_public_socket(handover_path: str, timeout_s: float = 10.0):
    """The standby side: connect to the live front end and receive the public listening socket. Returns (the socket, the open control connection to send RETIRE on)."""
    loop = asyncio.get_running_loop()
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.setblocking(False)
    await asyncio.wait_for(loop.sock_connect(s, handover_path), timeout_s)
    s.setblocking(True)
    s.settimeout(timeout_s)
    s.sendall(b"GIVE\n")
    _msg, fds, _flags, _addr = socket.recv_fds(s, 16, 1)
    if not fds:
        raise RuntimeError("the live front end sent no socket")
    got = socket.socket(fileno=fds[0])
    got.set_inheritable(True)
    return got, s


async def _become_live(server, public: socket.socket, my_sock: str, live_file: str, me: str) -> Handover:
    """From now on this process is the live front end: it answers the hand-over socket and is the one the next standby asks."""
    handover = Handover(server, public, my_sock)
    await handover.start()
    tmp = f"{live_file}.tmp{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(me + "\n")
    os.replace(tmp, live_file)
    logger.info("[serve] live; hand-over socket at %s", my_sock)
    return handover


# ships-off: ORW-1475 a process role, not a feature: ORWELL_FE_SERVE_GATE is set only on the second front end of an in-place update (it waits for its health turn).
async def _standby_takeover(server, live_file: str, hdir: str):
    """Wait for promotion, then take the public socket from whichever instance is live. Returns the socket (this process now accepts on it), or None when promotion failed."""
    from src import fe_standby
    while not fe_standby.STATE.activated and not fe_standby.STATE.failed:
        await asyncio.sleep(0.02)
    if fe_standby.STATE.failed:
        return None
    if os.environ.get("ORWELL_FE_SERVE_GATE") == "1":
        # The update plays a health turn on this process first; it writes this flag only if the turn worked (else it stops this process and the old one keeps serving).
        serve = os.path.join(os.environ.get("ORWELL_RUN_DIR") or "/run/orwell", f"serve-{fe_standby.instance_id()}")
        while not os.path.exists(serve):
            await asyncio.sleep(0.02)
    with open(live_file, "r", encoding="utf-8") as fh:
        live = "".join(c for c in fh.read().strip() if c.isalnum() or c in "-_")[:32]
    sock, ctl = await take_public_socket(os.path.join(hdir, f"{live}.sock"))
    await add_listener(server, sock)
    logger.info("[serve] now accepting on the public socket (taken from %s)", live)
    ctl.sendall(b"RETIRE\n")
    ctl.settimeout(10)
    try:
        ctl.recv(8)
    except OSError:
        pass
    ctl.close()
    fe_standby.STATE.took_public = True
    return sock


# ships-off: ORW-1475 a process role, not a feature: ORWELL_FE_STANDBY marks the second front end of an in-place update (deploy/orwell_slot.py sets it); the live one never has it.
def main(argv: Optional[List[str]] = None) -> int:
    import uvicorn
    ap = argparse.ArgumentParser()
    ap.add_argument("app", nargs="?", default="app:app")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--proxy-headers", action="store_true")
    ap.add_argument("--forwarded-allow-ips", default=None)
    ap.add_argument("--timeout-graceful-shutdown", type=int, default=None)
    ap.add_argument("--log-level", default=None)
    a = ap.parse_args(argv)

    standby = os.environ.get("ORWELL_FE_STANDBY", "").strip().lower() in ("1", "true", "yes", "on")
    hdir = os.environ.get("ORWELL_FE_HANDOVER_DIR", "").strip()
    me = "".join(c for c in os.environ.get("ORWELL_FE_INSTANCE", "").strip() if c.isalnum() or c in "-_")[:32] or "fe"
    my_sock = os.path.join(hdir, f"{me}.sock") if hdir else ""      # this process's own hand-over socket (never shared, so one process's exit cannot remove another's)
    live_file = os.path.join(hdir, "live") if hdir else ""          # names the instance that holds the public socket now
    config = uvicorn.Config(a.app, host=a.host, port=a.port, proxy_headers=a.proxy_headers, forwarded_allow_ips=a.forwarded_allow_ips,
                            timeout_graceful_shutdown=a.timeout_graceful_shutdown, log_level=a.log_level or "info")
    server = uvicorn.Server(config)
    # the socket this process listens on from the start: the public one for a live front end, the private one for a standby (its --port)
    sock = _public_socket(a.host, a.port, config.backlog)

    async def run() -> None:
        tasks: List[asyncio.Task] = []
        handover: Optional[Handover] = None

        async def after_start() -> None:
            nonlocal handover
            while not server.started:
                await asyncio.sleep(0.02)
            control = os.environ.get("ORWELL_FE_CONTROL_PORT", "").strip()
            if control.isdigit() and not standby:   # the update asks this process its state on loopback, whatever the public bind is (a standby's own --port already is that)
                await add_listener(server, _public_socket("127.0.0.1", int(control), config.backlog))
            if hdir and not standby:
                handover = await _become_live(server, sock, my_sock, live_file, me)
            elif hdir and standby:
                got = await _standby_takeover(server, live_file, hdir)
                if got is not None:
                    handover = await _become_live(server, got, my_sock, live_file, me)
        tasks.append(asyncio.create_task(after_start()))
        try:
            await server.serve(sockets=[sock])
        finally:
            for t in tasks:
                t.cancel()
            if handover and handover._unix:
                handover._unix.close()
                try:
                    os.unlink(my_sock)
                except OSError:
                    pass
    asyncio.run(run())
    return 0


if __name__ == "__main__":
    sys.exit(main())

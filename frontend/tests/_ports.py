"""One shared way for a test to get a listen port (ORW-414): ask the kernel for a free one (bind port 0), never hard-code one.

Browser tests used to bind fixed ports (8796..8799, 8967, 8968, 8893...), so two of them could not run at once inside a CI shard and a
stray local server on the same port made them flaky. Every test stack (front end, engine, stub model, static fixture server) takes its port
from `free_port()` and passes it down (`--port`, `ORWELL_ENGINE_PORT`, a `base_url`). `test_orw414_no_fixed_browser_ports.py` fails on a new
hard-coded listen port in a browser test.

`free_port()` binds 127.0.0.1:0 and reads the port; it KEEPS the probe socket (ORW-1606) so no other process can take the port before the child binds it. This module also never
returns the same port twice in one process.
"""
from __future__ import annotations

import os
import socket
import threading

_lock = threading.Lock()
_handed_out: set[int] = set()


_holders: dict[int, socket.socket] = {}


def free_port(host: str = "127.0.0.1") -> int:
    """A port nobody else holds, kept HELD by this process (ORW-1606).

    The probe socket stays open, bound with SO_REUSEADDR and never listening. A server that sets SO_REUSEADDR (uvicorn/asyncio, Node/libuv, the stdlib http servers all do) can still bind
    the port, but no other process on the runner can take it in the window between asking for the port and the child binding it, and the kernel's ephemeral client ports skip a bound
    port. The holder lives for the life of the test process.
    """
    for _ in range(50):
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind((host, 0))
        port = probe.getsockname()[1]
        with _lock:
            if port not in _handed_out:
                _handed_out.add(port)
                _holders[port] = probe
                return port
        probe.close()
    raise RuntimeError("could not find an unused local port")


# ORW-1606: a child process cannot inherit a socket we bound, so `free_port()` (bind, read, close) leaves a small window in which another process on the
# runner can take the port before the child binds it (Errno 98). A subprocess server therefore boots through `boot_server`: it takes a fresh port per attempt and,
# when the child exits at once with an address-in-use error, tries again on another port. Any other early exit (a real startup failure) is reported at once.
_PORT_RACE = ("address already in use", "errno 98", "eaddrinuse")


def lost_the_port_race(log_path: str) -> bool:
    try:
        with open(log_path, "r", errors="replace") as fh:
            text = fh.read().lower()
    except OSError:
        return False
    return any(marker in text for marker in _PORT_RACE)


def _child_listens(pid: int, port: int):
    """True when process `pid` holds a listening socket on `port`, False when it does not, None when that cannot be read here (no /proc): the caller then trusts the readiness answer."""
    try:
        inodes = set()
        for fd in os.listdir(f"/proc/{pid}/fd"):
            try:
                link = os.readlink(f"/proc/{pid}/fd/{fd}")
            except OSError:
                continue
            if link.startswith("socket:["):
                inodes.add(link[8:-1])
        want = f"{port:04X}"
        for table in ("/proc/net/tcp", "/proc/net/tcp6"):
            try:
                with open(table, "r") as fh:
                    rows = fh.read().splitlines()[1:]
            except OSError:
                continue
            for row in rows:
                cols = row.split()
                if len(cols) > 9 and cols[3] == "0A" and cols[1].rsplit(":", 1)[-1] == want and cols[9] in inodes:
                    return True
        return False
    except OSError:
        return None


def boot_server(spawn, *, ready_path: str = "/openapi.json", budget_s: float = 60.0, attempts: int = 4, host: str = "127.0.0.1"):
    """`spawn(port) -> (process, log_path)`. Returns `(process, base_url)` once the server answers `ready_path`; raises RuntimeError when it never does."""
    import time
    import urllib.request

    last = ""
    for _ in range(attempts):
        port = free_port(host)
        proc, log_path = spawn(port)
        base = f"http://{host}:{port}"
        deadline = time.monotonic() + budget_s
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            try:
                urllib.request.urlopen(base + ready_path, timeout=2)
                if _child_listens(proc.pid, port) is False:
                    time.sleep(0.2)   # something ELSE answered on this port: keep waiting for the child to bind or exit (then the race retry takes over)
                    continue
                return proc, base
            except Exception:
                time.sleep(0.2)
        else:
            proc.terminate()
            raise RuntimeError(f"the server never became ready on {base}; see {log_path}")
        last = log_path
        if not lost_the_port_race(log_path):
            raise RuntimeError(f"the server exited early; see {log_path}")
    raise RuntimeError(f"the server lost the port race {attempts} times; see {last}")

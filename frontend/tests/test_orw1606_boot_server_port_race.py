"""ORW-1606: a subprocess test server takes its port from `free_port()`, which closes its probe socket before the child binds, so another process can take the port in between (Errno 98).
`boot_server` takes a fresh port per attempt and tries again when the child dies on an address-in-use error. A real child process, a port we hold ourselves to force the race, no mocks."""
import socket
import subprocess
import sys

import pytest

from _ports import boot_server, lost_the_port_race

_CHILD = r"""
import http.server, sys
http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), http.server.SimpleHTTPRequestHandler).serve_forever()
"""


def _spawner(tmp_path, hold_first):
    held, ports = [], []

    def spawn(port):
        ports.append(port)
        if hold_first and len(ports) == 1:  # another process takes the port before the child binds it
            s = socket.socket()
            s.bind(("127.0.0.1", port))
            s.listen(1)
            held.append(s)
        log = str(tmp_path / f"child-{len(ports)}.log")
        return subprocess.Popen([sys.executable, "-c", _CHILD, str(port)], stdout=open(log, "w"), stderr=subprocess.STDOUT), log

    return spawn, held, ports


def test_a_child_that_loses_the_port_race_is_started_again_on_a_fresh_port(tmp_path):
    spawn, held, ports = _spawner(tmp_path, hold_first=True)
    proc, base = boot_server(spawn, ready_path="/", budget_s=20)
    try:
        assert len(ports) == 2 and ports[0] != ports[1], ports
        assert base.endswith(f":{ports[1]}")
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        for s in held:
            s.close()


def test_a_clean_start_takes_one_attempt(tmp_path):
    spawn, _held, ports = _spawner(tmp_path, hold_first=False)
    proc, _base = boot_server(spawn, ready_path="/", budget_s=20)
    try:
        assert len(ports) == 1
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_a_child_that_dies_for_another_reason_is_not_retried(tmp_path):
    ports = []

    def spawn(port):
        ports.append(port)
        log = str(tmp_path / "bad.log")
        return subprocess.Popen([sys.executable, "-c", "raise SystemExit('a real startup failure')"], stdout=open(log, "w"), stderr=subprocess.STDOUT), log

    with pytest.raises(RuntimeError, match="exited early"):
        boot_server(spawn, ready_path="/", budget_s=10)
    assert len(ports) == 1


def test_the_log_reader_recognises_the_address_in_use_wording(tmp_path):
    log = tmp_path / "l.log"
    log.write_text("OSError: [Errno 98] error while attempting to bind on address ('127.0.0.1', 1): address already in use\n")
    assert lost_the_port_race(str(log))
    log.write_text("ImportError: no module named x\n")
    assert not lost_the_port_race(str(log))
    assert not lost_the_port_race(str(tmp_path / "missing.log"))

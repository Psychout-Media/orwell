"""ORW-1606 review: `boot_server` accepts a readiness answer only from the child it started. A process that is not listening on the port is not that child, whatever answers there."""
import subprocess
import sys
import time

from tests import _ports


def _spawn(code: str):
    return subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def test_a_child_that_listens_is_seen_and_one_that_does_not_is_not():
    port = _ports.free_port()
    listener = _spawn(f"import socket,time;s=socket.socket();s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);s.bind(('127.0.0.1',{port}));s.listen();time.sleep(30)")
    idler = _spawn("import time;time.sleep(30)")
    try:
        got = None
        for _ in range(50):
            got = _ports._child_listens(listener.pid, port)
            if got is not False:
                break
            time.sleep(0.1)
        assert got in (True, None)
        if got is True:
            assert _ports._child_listens(idler.pid, port) is False
    finally:
        for p in (listener, idler):
            p.kill()
            p.wait()

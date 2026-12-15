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


def _spawner(tmp_path, lose_first):
    ports = []

    def spawn(port):
        ports.append(port)
        log = str(tmp_path / f"child-{len(ports)}.log")
        if lose_first and len(ports) == 1:  # another process took the port before the child bound it: the child dies on the bind error
            cmd = [sys.executable, "-c", "import sys; sys.stderr.write('OSError: [Errno 98] error while attempting to bind: address already in use\\n'); sys.exit(1)"]
        else:
            cmd = [sys.executable, "-c", _CHILD, str(port)]
        return subprocess.Popen(cmd, stdout=open(log, "w"), stderr=subprocess.STDOUT), log

    return spawn, ports


def test_a_child_that_loses_the_port_race_is_started_again_on_a_fresh_port(tmp_path):
    spawn, ports = _spawner(tmp_path, lose_first=True)
    proc, base = boot_server(spawn, ready_path="/", budget_s=20)
    try:
        assert len(ports) == 2 and ports[0] != ports[1], ports
        assert base.endswith(f":{ports[1]}")
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_a_clean_start_takes_one_attempt(tmp_path):
    spawn, ports = _spawner(tmp_path, lose_first=False)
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


def test_a_port_from_free_port_is_held_so_no_other_process_can_take_it_yet_the_child_can_bind_it(tmp_path):
    """The window the card names: between asking for a port and the child binding it. A port from `free_port()` is held, so a stranger's bind is refused, while uvicorn, Node and the stdlib servers (which set SO_REUSEADDR) still bind it."""
    import shutil

    from _ports import free_port

    port = free_port()
    stranger = socket.socket()
    with pytest.raises(OSError):
        stranger.bind(("127.0.0.1", port))  # a process that does not set SO_REUSEADDR cannot take it
    stranger.close()
    kids = {
        "stdlib": [sys.executable, "-c", _CHILD, str(port)],
        "uvicorn": [sys.executable, "-m", "uvicorn", "--app-dir", str(tmp_path), "tiny:app", "--host", "127.0.0.1", "--port", str(port)],
    }
    (tmp_path / "tiny.py").write_text("async def app(scope, receive, send):\n    if scope['type'] == 'http':\n        await send({'type': 'http.response.start', 'status': 200, 'headers': []})\n        await send({'type': 'http.response.body', 'body': b'ok'})\n")
    node = shutil.which("node")
    if node:
        kids["node"] = [node, "-e", f"require('http').createServer((q,r)=>r.end('ok')).listen({port},'127.0.0.1')"]
    for name, cmd in kids.items():
        p2 = free_port()
        cmd = [c.replace(str(port), str(p2)) if c == str(port) else c for c in cmd]
        cmd = [c.replace(f"listen({port}", f"listen({p2}") for c in cmd]
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            import time
            import urllib.request
            for _ in range(100):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{p2}/", timeout=1)
                    break
                except Exception:
                    assert proc.poll() is None, f"{name} could not bind the held port"
                    time.sleep(0.2)
            else:
                pytest.fail(f"{name} never answered on its held port")
        finally:
            proc.terminate()
            proc.wait(timeout=10)


def test_no_browser_test_picks_its_own_port():
    """ORW-1606: every subprocess server's port comes from `_ports` (held, or `boot_server`'s retry); no test file defines its own free-port probe or binds a literal port to hand to a child."""
    import re
    from pathlib import Path

    bad = []
    for path in sorted(Path(__file__).parent.glob("test_*.py")):
        if path.name in (Path(__file__).name, "test_deploy_lifecycle_honesty.py"):  # the second occupies a port ON PURPOSE (a foreign listener the script must refuse)
            continue
        text = path.read_text(encoding="utf-8")
        if re.search(r"^def _free_port\(", text, re.M) or re.search(r"bind\(\(\s*[\"']127\.0\.0\.1[\"']\s*,\s*0\s*\)\)[\s\S]{0,200}getsockname", text):
            bad.append(path.name)
    assert not bad, f"these test files probe for a port themselves instead of using tests/_ports.py: {bad}"

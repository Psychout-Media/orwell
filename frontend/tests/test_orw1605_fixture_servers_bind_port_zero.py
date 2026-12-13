"""ORW-1605: a test fixture server binds port 0 itself; it never binds a port it looked up earlier.

`free_port()` closes its probe socket before the caller binds, so another process on the runner can take the port in between
(`OSError: [Errno 98] Address already in use` at fixture setup). An in-process server must bind ("127.0.0.1", 0) and read the real
port from `server_address`. (Subprocess stacks such as uvicorn still need `free_port()`: they cannot inherit a bound socket.)
"""
import pathlib
import re
import socketserver
import http.server
import threading

TESTS = pathlib.Path(__file__).resolve().parent

# an in-process server class instantiated with a name/number port instead of 0
_BIND = re.compile(r"""(?:TCPServer|HTTPServer|ThreadingHTTPServer|\b_Q)\(\s*\(\s*["'][\d.]*["']\s*,\s*([^),]+)\)""")


def test_no_fixture_server_binds_a_pre_chosen_port():
    offenders = []
    for p in sorted(TESTS.glob("*.py")):
        if p.name in {pathlib.Path(__file__).name, "test_orw414_no_fixed_browser_ports.py"}:  # guards whose samples quote the bad shape
            continue
        for n, line in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            m = _BIND.search(line)
            if m and m.group(1).strip() != "0" and "sys.argv" not in m.group(1):
                offenders.append(f"{p.name}:{n}: {line.strip()}")
    assert not offenders, "bind port 0 and read server_address[1]:\n" + "\n".join(offenders)


def test_the_guard_sees_the_bad_shape():
    assert _BIND.search('httpd = _Q(("127.0.0.1", _PORT), handler)').group(1).strip() != "0"
    assert _BIND.search('s = ThreadingHTTPServer(("127.0.0.1", stub_port), H)').group(1).strip() != "0"
    assert _BIND.search('srv = HTTPServer(("127.0.0.1", 0), H)').group(1).strip() == "0"


def test_back_to_back_port_zero_servers_never_share_a_port():
    class _Q(socketserver.TCPServer):
        allow_reuse_address = True

    servers = [_Q(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler) for _ in range(8)]
    try:
        ports = [s.server_address[1] for s in servers]
        assert all(ports) and len(set(ports)) == len(ports)
        t = threading.Thread(target=servers[0].serve_forever, daemon=True)
        t.start()
        servers[0].shutdown()
    finally:
        for s in servers:
            s.server_close()

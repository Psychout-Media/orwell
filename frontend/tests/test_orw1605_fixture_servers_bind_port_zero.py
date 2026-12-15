"""ORW-1605: a test fixture server binds port 0 itself; it never binds a port it looked up earlier.

`free_port()` closes its probe socket before the caller binds, so another process on the runner can take the port in between
(`OSError: [Errno 98] Address already in use` at fixture setup). An in-process server must bind ("127.0.0.1", 0) and read the real
port from `server_address`. (Subprocess stacks such as uvicorn still need `free_port()`: they cannot inherit a bound socket.)
"""
import ast
import pathlib
import socketserver
import http.server
import threading

TESTS = pathlib.Path(__file__).resolve().parent
_GUARDS = {pathlib.Path(__file__).name, "test_orw414_no_fixed_browser_ports.py"}  # guards whose samples quote the bad shape
_SERVERS = {"TCPServer", "HTTPServer", "ThreadingHTTPServer", "_Q"}


def _bad_binds(source: str):
    """Line numbers of in-process server constructions whose (host, port) address is not an explicit port 0.

    Parsed with `ast`, so a call split over several lines and any host expression (an IPv4 literal, "localhost", "::1", a variable) are
    all seen. The port element must be the literal 0; anything else (a number, a name, a call) fails. A server whose port comes from
    the command line of a child script carries `# port-from-argv` on its call line and is allowed.
    """
    lines = source.splitlines()
    out = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
        if name not in _SERVERS or not node.args or not isinstance(node.args[0], ast.Tuple) or len(node.args[0].elts) != 2:
            continue
        port = node.args[0].elts[1]
        if isinstance(port, ast.Constant) and port.value == 0:
            continue
        if "port-from-argv" in lines[node.lineno - 1]:
            continue
        out.append(node.lineno)
    return out


def test_no_fixture_server_binds_a_pre_chosen_port():
    offenders = []
    for p in sorted(TESTS.glob("*.py")):
        if p.name in _GUARDS:
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        try:
            bad = _bad_binds(text)
        except SyntaxError:
            continue
        offenders += [f"{p.name}:{n}" for n in bad]
    assert not offenders, "bind port 0 and read server_address[1]:\n" + "\n".join(offenders)


def test_the_guard_sees_the_bad_shapes():
    bad = [
        'httpd = _Q(("127.0.0.1", _PORT), handler)',
        'ThreadingHTTPServer(("127.0.0.1", 8801), H)',
        'ThreadingHTTPServer(\n    ("127.0.0.1", stub_port),\n    H)',          # split over lines
        'http.server.HTTPServer(("localhost", 8801), H)',                           # non-numeric host
        'socketserver.TCPServer(("::1", free_port()), H)',                          # IPv6 host, looked-up port
        'HTTPServer((host, port), H)',                                              # host variable
    ]
    for src in bad:
        assert _bad_binds(src), src
    good = [
        'HTTPServer(("127.0.0.1", 0), H)',
        'ThreadingHTTPServer(\n    ("localhost", 0),\n    H)',
        'HTTPServer(("127.0.0.1", int(sys.argv[1])), H)  # port-from-argv',
        'foo(("127.0.0.1", 80))',
    ]
    for src in good:
        assert not _bad_binds(src), src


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

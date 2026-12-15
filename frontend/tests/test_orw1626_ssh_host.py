"""ORW-1626: a remote host that starts with '-' is never handed to ssh, '--' goes before a good one, and the endpoint match is exact."""
import asyncio

import pytest

from src.ssh_host import is_valid_ssh_host, ssh_host_arg


@pytest.mark.parametrize("bad", ["-oProxyCommand=x", "-o ProxyCommand=x", "user@-oProxyCommand=x", "", "a b", "host;rm -rf /", "$(id)", "host'x"])
def test_bad_hosts_are_refused(bad):
    assert not is_valid_ssh_host(bad)
    with pytest.raises(ValueError):
        ssh_host_arg(bad)


@pytest.mark.parametrize("good", ["gpu-box", "192.0.2.5", "user@gpu.example.com", "::1", "fe80::1"])
def test_plain_hosts_pass_with_a_double_dash(good):
    assert ssh_host_arg(good).startswith("-- ")


def test_stop_serve_refuses_an_option_host_and_guards_a_good_one(monkeypatch):
    from src import cookbook_serve_lifecycle as c
    sent = []

    class R:
        status_code = 200
        content = b"{}"
        def json(self):
            return {"exit_code": 0}

    class Client:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, json=None, headers=None, **kw):
            sent.append(json["command"]); return R()

    monkeypatch.setattr(c, "in_process_client", lambda *a, **k: Client())  # ORW-179: the lifecycle loop calls in process
    assert asyncio.run(c._stop_serve("s1", "-oProxyCommand=x", "")) is False and sent == []
    asyncio.run(c._stop_serve("s1", "gpu-box", ""))
    assert sent and " -- gpu-box " in sent[0]


def test_the_endpoint_fallback_is_an_exact_host_and_port(monkeypatch):
    """ORW-1629: drives the real `_delete_endpoint_for_task` against a stubbed client: a 'host:8080' endpoint is not deleted for a 'host:80' serve, and a 'host:80' one is (the scheme may differ)."""
    from src import cookbook_serve_lifecycle as c
    deleted = []
    eps = [{"id": "near", "base_url": "https://gpu-box:8080/v1"}, {"id": "exact", "base_url": "https://gpu-box:80/v1"}]

    class R:
        status_code = 200
        content = b"[]"
        def json(self):
            return eps

    class Client:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url, **kw): return R()
        async def delete(self, url, **kw):
            deleted.append(url.rsplit("/", 1)[-1]); return R()

    monkeypatch.setattr(c, "in_process_client", lambda *a, **k: Client())
    task = {"remoteHost": "user@gpu-box", "payload": {"_cmd": "serve --port 80"}}
    asyncio.run(c._delete_endpoint_for_task(task))
    assert deleted == ["exact"]
    deleted.clear()
    eps[1:] = []  # only the 8080 endpoint is registered
    asyncio.run(c._delete_endpoint_for_task(task))
    assert deleted == []


def test_cookbook_helper_ssh_lines_refuse_an_option_host_and_guard_a_good_one():
    from routes.cookbook_helpers import _ssh, _ssh_ps
    for fn in (lambda h: _ssh(h, "ls"), lambda h: _ssh_ps(h, "x.ps1")):
        with pytest.raises(ValueError):
            fn("-oProxyCommand=x")
        assert " -- gpu-box " in fn("gpu-box")


def test_codex_routes_ssh_lines_all_go_through_the_check():
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[1] / "routes" / "codex_routes.py").read_text()
    assert src.count("ssh_host_arg(host)") == 3
    assert "ssh {port_flag}{host}" not in src and "ssh {shlex.quote(host)}" not in src


def test_a_host_alias_with_an_underscore_is_accepted():
    from src.ssh_host import is_valid_ssh_host
    assert is_valid_ssh_host("user@gpu_box") and is_valid_ssh_host("gpu_box")
    assert not is_valid_ssh_host("-oProxyCommand=x") and not is_valid_ssh_host("a b")

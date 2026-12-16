"""ORW-1674: the stub narrator answers like an OpenAI-compatible endpoint (offline, loopback only)."""
import json, os, sys, threading, urllib.request
from http.server import ThreadingHTTPServer
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stub_narrator as sn  # noqa: E402


def _serve():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), sn.H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d" % srv.server_address[1]


def _post(base, body):
    req = urllib.request.Request(base + "/v1/chat/completions", json.dumps(body).encode(), {"content-type": "application/json"})
    return urllib.request.urlopen(req, timeout=5).read().decode()


def test_models_plain_stream_and_forced_tool():
    srv, base = _serve()
    try:
        assert json.load(urllib.request.urlopen(base + "/v1/models", timeout=5))["data"][0]["id"] == sn.MODEL
        plain = json.loads(_post(base, {"messages": [{"role": "user", "content": "hi"}]}))
        assert plain["choices"][0]["message"]["content"] and plain["usage"]["prompt_tokens"] > 0
        forced = json.loads(_post(base, {"messages": [], "tool_choice": {"type": "function", "function": {"name": "advanceGame"}}}))
        assert forced["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "advanceGame"
        sse = _post(base, {"messages": [{"role": "user", "content": "hi"}], "stream": True})
        chunks = [json.loads(l[6:]) for l in sse.split("\n\n") if l.startswith("data: {")]
        assert "".join(c["choices"][0]["delta"].get("content", "") for c in chunks).strip() and any(c.get("usage") for c in chunks) and sse.rstrip().endswith("[DONE]")
    finally:
        srv.shutdown()

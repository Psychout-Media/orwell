#!/usr/bin/env python3
"""ORW-1674: a fake OpenAI-compatible model endpoint for proving the live-run harness on a local stack with NO real model and no spend.

    python3 scripts/live-run/stub_narrator.py --port 18999

Serves GET /v1/models and POST /v1/chat/completions (streamed or not). It answers every call with a short fixed line of narration and token usage; when the request forces a
tool (``tool_choice`` naming a function) it answers with that one tool called with ``{}``. It never reads game state, so a season played against it exercises the harness, the
ledger, the timing file and the model-call archive, NOT the quality of any narration. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL = "stub-narrator"
LINES = ("The house hums along; someone laughs in the next room.", "A cabinet closes. The kitchen settles back into its afternoon.", "Nobody answers right away; the clock on the wall ticks.")
CALLS = {"n": 0}


def forced_tool(body: dict) -> str | None:
    tc = body.get("tool_choice")
    if isinstance(tc, dict):
        fn = (tc.get("function") or {}).get("name")
        return str(fn) if fn else None
    return None


def usage_for(body: dict, text: str) -> dict:
    n = max(1, len(json.dumps(body.get("messages") or [])) // 4)
    return {"prompt_tokens": n, "completion_tokens": max(1, len(text) // 4), "total_tokens": n + max(1, len(text) // 4), "prompt_tokens_details": {"cached_tokens": int(n * 0.9)}}


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):  # quiet
        pass

    def _json(self, code: int, obj: dict) -> None:
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path.rstrip("/").endswith("/models"):
            return self._json(200, {"object": "list", "data": [{"id": MODEL, "object": "model", "owned_by": "stub"}]})
        self._json(404, {"error": "not found"})

    def do_POST(self):
        n = int(self.headers.get("content-length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self._json(400, {"error": "bad json"})
        if not self.path.rstrip("/").endswith("/chat/completions"):
            return self._json(404, {"error": "not found"})
        CALLS["n"] += 1
        tool = forced_tool(body)
        text = "" if tool else LINES[CALLS["n"] % len(LINES)]
        calls = [{"index": 0, "id": "call_%d" % CALLS["n"], "type": "function", "function": {"name": tool, "arguments": "{}"}}] if tool else None
        u = usage_for(body, text or "{}")
        cid = "stub-%d" % CALLS["n"]
        if not body.get("stream"):
            msg = {"role": "assistant", "content": text or None}
            if calls:
                msg["tool_calls"] = calls
            return self._json(200, {"id": cid, "object": "chat.completion", "created": int(time.time()), "model": MODEL, "choices": [{"index": 0, "message": msg, "finish_reason": "tool_calls" if calls else "stop"}], "usage": u})
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("cache-control", "no-cache")
        self.send_header("connection", "close")
        self.end_headers()

        def send(delta: dict, finish=None, usage=None):
            ch = {"id": cid, "object": "chat.completion.chunk", "created": int(time.time()), "model": MODEL, "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
            if usage:
                ch["usage"] = usage
            self.wfile.write(b"data: " + json.dumps(ch).encode() + b"\n\n")
            self.wfile.flush()

        send({"role": "assistant"})
        if calls:
            send({"tool_calls": calls})
        else:
            for w in text.split(" "):
                send({"content": w + " "})
        send({}, "tool_calls" if calls else "stop")
        send({}, None, u)
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()
        self.close_connection = True


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18999)
    a = ap.parse_args(argv)
    ThreadingHTTPServer(("127.0.0.1", a.port), H).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

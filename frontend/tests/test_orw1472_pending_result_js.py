"""ORW-1472: the page follows a 202 "still working" answer to the real result (node behaviour; no network, no model)."""
import os
import shutil
import subprocess
import textwrap

import pytest

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(FRONTEND, "static", "js", "orwellPendingResult.js")

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node required")

PRELUDE = """
const assert = require("assert");
global.window = global;
global.location = { href: "http://x/", origin: "http://x" };
global.setTimeout = (f) => { f(); return 0; };   // waits are instant; the policy, not the clock, is under test
const calls = [];
const json = (status, body, headers) => new Response(JSON.stringify(body), { status, headers: Object.assign({ "Content-Type": "application/json" }, headers || {}) });
const pending = (t) => json(202, { pending: true, token: t }, { "X-Orwell-Pending": t });
function install(handler) { global.fetch = (u, init) => { calls.push({ u: String(u), init: init || {} }); return Promise.resolve().then(() => handler(String(u), init || {}, calls.length)); }; }
"""


def run(body, tmp_path):
    h = tmp_path / "h.js"
    h.write_text(PRELUDE + "\n(async () => {\n" + textwrap.dedent(body) + f"\n}})().then(() => console.log('ok'), e => {{ console.error(e); process.exit(1); }});\n")
    # the module under test is required AFTER install() so it wraps the test's fetch
    r = subprocess.run(["node", str(h)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "ok" in r.stdout, r.stderr


def test_a_202_is_followed_to_the_real_answer_and_a_write_carries_one_request_id(tmp_path):
    run(f"""
        let polls = 0;
        install((u, init) => {{
          if (u.startsWith("/api/request-result/")) {{ polls++; return polls < 3 ? pending("T1") : json(200, {{ answer: "real" }}); }}
          return pending("T1");
        }});
        require({JS!r});
        const r = await fetch("/api/orwell/next-season", {{ method: "POST", body: "{{}}" }});
        assert.strictEqual(r.status, 200);
        assert.deepStrictEqual(await r.json(), {{ answer: "real" }});
        const writes = calls.filter(c => c.u === "/api/orwell/next-season");
        assert.strictEqual(writes.length, 1, "the write was sent once");
        const rid = writes[0].init.headers.get("X-Orwell-Request-Id");
        assert.ok(rid && rid.length >= 8, "the write carries a request id");
        assert.strictEqual(calls.filter(c => c.u.startsWith("/api/request-result/")).length, 3);
    """, tmp_path)


def test_reads_carry_no_request_id_and_other_urls_are_untouched(tmp_path):
    run(f"""
        install(() => json(200, {{ ok: 1 }}));
        require({JS!r});
        await fetch("/api/orwell/state");
        assert.ok(!calls[0].init.headers, "a GET gets no header");
        await fetch("/static/x.js", {{ method: "POST" }});
        assert.ok(!(calls[1].init.headers), "non-/api/ untouched");
        await fetch("https://other.example/api/x", {{ method: "POST" }});
        assert.ok(!(calls[2].init.headers), "cross-origin untouched");
        assert.strictEqual(calls.length, 3);
    """, tmp_path)


def test_a_hung_read_the_server_stopped_is_retried_with_a_growing_wait_then_told_the_truth(tmp_path):
    run(f"""
        install((u) => u.startsWith("/api/request-result/")
          ? json(504, {{ failed: true, detail: "it did not finish", retry_safe: true }})
          : pending("T2"));
        require({JS!r});
        const r = await fetch("/api/orwell/state");
        assert.strictEqual(r.status, 504, "after the 3rd failed try the truthful failure reaches the page");
        assert.strictEqual((await r.json()).failed, true);
        assert.strictEqual(calls.filter(c => c.u === "/api/orwell/state").length, 3, "3 tries in all");
    """, tmp_path)


def test_a_hung_read_that_recovers_on_the_retry_delivers_that_answer(tmp_path):
    run(f"""
        let first = true;
        install((u) => {{
          if (u.startsWith("/api/request-result/")) return json(504, {{ failed: true, detail: "stopped", retry_safe: true }});
          if (first) {{ first = false; return pending("T3"); }}
          return json(200, {{ answer: "second try" }});
        }});
        require({JS!r});
        const r = await fetch("/api/orwell/roster");
        assert.strictEqual(r.status, 200);
        assert.deepStrictEqual(await r.json(), {{ answer: "second try" }});
    """, tmp_path)


def test_a_hung_write_that_is_not_retry_safe_is_never_resent(tmp_path):
    run(f"""
        install((u) => u.startsWith("/api/request-result/")
          ? json(504, {{ failed: true, detail: "it did not finish", retry_safe: false }})
          : pending("T4"));
        require({JS!r});
        const r = await fetch("/api/orwell/next-season", {{ method: "POST", body: "{{}}" }});
        assert.strictEqual(r.status, 504);
        assert.strictEqual((await r.json()).detail, "it did not finish");
        assert.strictEqual(calls.filter(c => c.u === "/api/orwell/next-season").length, 1, "sent once; the player is told the truth");
    """, tmp_path)


def test_a_retry_safe_write_is_resent_with_the_same_request_id(tmp_path):
    run(f"""
        let n = 0;
        install((u) => u.startsWith("/api/request-result/")
          ? json(504, {{ failed: true, detail: "stopped", retry_safe: true }})
          : (++n < 3 ? pending("T5") : json(200, {{ done: true }})));
        require({JS!r});
        const r = await fetch("/api/orwell/decision", {{ method: "POST", body: "{{}}" }});
        assert.strictEqual(r.status, 200);
        const rids = calls.filter(c => c.u === "/api/orwell/decision").map(c => c.init.headers.get("X-Orwell-Request-Id"));
        assert.strictEqual(rids.length, 3);
        assert.ok(rids[0] && rids[0] === rids[1] && rids[1] === rids[2], "one id across the retries");
    """, tmp_path)


def test_a_gone_answer_is_reread_for_a_read_and_reported_for_a_write(tmp_path):
    run(f"""
        let gets = 0;
        install((u, init) => {{
          if (u.startsWith("/api/request-result/")) return json(404, {{ gone: true }});
          return (init.method === "POST" || ++gets < 2) ? pending("T6") : json(200, {{ ok: "reread" }});
        }});
        require({JS!r});
        const g = await fetch("/api/orwell/state");
        assert.strictEqual(g.status, 200, "a read is simply read again");
        const w = await fetch("/api/orwell/reset-progress", {{ method: "POST", body: "{{}}" }});
        assert.strictEqual(w.status, 503, "a write is never silently repeated: the player is told");
        assert.strictEqual(calls.filter(c => c.u === "/api/orwell/reset-progress").length, 1);
    """, tmp_path)


def test_a_dropped_poll_keeps_asking_and_an_abort_stops(tmp_path):
    run(f"""
        let polls = 0, mode = "drop";
        install((u) => {{
          if (u.startsWith("/api/request-result/")) {{
            if (mode === "abort") {{ const e = new Error("aborted"); e.name = "AbortError"; throw e; }}
            if (++polls < 3) throw new TypeError("Load failed");
            return json(200, {{ ok: 1 }});
          }}
          return pending("T7");
        }});
        require({JS!r});
        const r = await fetch("/api/orwell/state");
        assert.strictEqual(r.status, 200);
        assert.strictEqual(polls, 3);
        mode = "abort";
        let aborted = false;
        await fetch("/api/orwell/state").catch((e) => {{ aborted = e.name === "AbortError"; }});
        assert.ok(aborted, "an abort ends the wait and reaches the caller");
    """, tmp_path)


def test_it_wraps_after_the_page_loads_and_before_the_read_coalescer():
    html = open(os.path.join(FRONTEND, "static", "index.html"), encoding="utf-8").read()
    assert html.index("orwellPendingResult.js") < html.index("orwellReadCoalesce.js")

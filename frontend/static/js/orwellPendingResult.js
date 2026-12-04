// ORW-1472: the page's end of the request limit. When a request has had no answer for the server's limit (45 s), the
// server no longer answers 504 over work that is still running (and then succeeds): it answers 202 with an
// X-Orwell-Pending token, keeps the handler running, and holds the finished answer at GET /api/request-result/<token>.
// This wraps window.fetch for same-origin /api/ calls ONLY: a 202 carrying that header is followed by polling until the REAL
// answer arrives, and that answer (status, headers, body) is what the caller's fetch resolves to, so no caller changes.
//   * every write (POST/PUT/PATCH/DELETE) carries a stable X-Orwell-Request-Id so the server never runs a repeat twice;
//   * a run the server had to stop (a true hang) is retried with a growing wait where repeating it is safe (GET, and the routes
//     the server names retry_safe), up to 3 tries; otherwise the caller gets the server's truthful failure answer;
//   * a held answer that is gone (the server restarted) is re-read for a GET, and for a write the caller is told so (never a silent repeat).
// Loaded BEFORE orwellReadCoalesce.js so the coalescer wraps this and shares one pending request across identical reads.
(function () {
  "use strict";
  if (typeof window === "undefined" || typeof window.fetch !== "function" || window.__orwellPendingResult) return;
  var POLL = "/api/request-result/";
  var PENDING = "X-Orwell-Pending";
  var RID = "X-Orwell-Request-Id";
  var MAX_WAIT_MS = 12 * 60 * 1000;   // a little past the server's 10 min ceiling
  var POLL_GAP_MS = 700;              // the server holds each poll ~15 s; this only spaces answers that came back at once
  var MAX_TRIES = 3;
  var realFetch = window.fetch.bind(window);

  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  function pathOf(u) { try { return new URL(u, window.location.href).pathname; } catch (_) { return ""; } }
  function sameOriginApi(u) {
    try {
      var x = new URL(u, window.location.href);
      return x.origin === window.location.origin && x.pathname.indexOf("/api/") === 0;
    } catch (_) { return false; }
  }
  function newRid() {
    try { if (window.crypto && window.crypto.randomUUID) return window.crypto.randomUUID(); } catch (_) { /* fall through */ }
    return "r" + Date.now().toString(36) + Math.random().toString(36).slice(2, 12);
  }
  function synth(status, detail) {
    return new Response(JSON.stringify({ error: detail, detail: detail, failed: true }),
      { status: status, headers: { "Content-Type": "application/json" } });
  }
  function isAbort(e) { return !!e && (e.name === "AbortError"); }

  function failureOf(r) {
    // The server's truthful failure answer carries {failed: true, retry_safe}; anything else is an ordinary answer.
    if (!r || r.ok || !/json/i.test(r.headers.get("Content-Type") || "")) return Promise.resolve(null);
    return r.clone().json().then(function (j) { return j && j.failed === true ? j : null; }, function () { return null; });
  }

  window.fetch = function (input, init) {
    var isStr = typeof input === "string" || (typeof URL !== "undefined" && input instanceof URL);
    var url = isStr ? String(input) : ((input && input.url) || "");
    if (!sameOriginApi(url) || pathOf(url).indexOf(POLL) === 0) return realFetch(input, init);
    var method = String((init && init.method) || (!isStr && input && input.method) || "GET").toUpperCase();
    var unsafe = method !== "GET" && method !== "HEAD" && method !== "OPTIONS";
    var signal = (init && init.signal) || (!isStr && input && input.signal) || undefined;
    var sendInit = init;
    if (unsafe && isStr) {
      var h = new Headers((init && init.headers) || undefined);
      if (!h.has(RID)) h.set(RID, newRid());
      sendInit = Object.assign({}, init || {}, { headers: h });
    }

    function attempt(n) {
      return realFetch(input, sendInit).then(function (r) {
        if (r.status === 202 && r.headers.get(PENDING)) return collect(r.headers.get(PENDING), n);
        return r;
      });
    }

    function collect(token, n) {
      var deadline = Date.now() + MAX_WAIT_MS, netFails = 0;
      function poll() {
        if (Date.now() > deadline) return Promise.resolve(synth(504, "That is still not finished after " + Math.round(MAX_WAIT_MS / 60000) + " minutes. It may yet complete; reload to see where things stand."));
        return realFetch(POLL + encodeURIComponent(token), { credentials: "same-origin", cache: "no-store", signal: signal }).then(function (r) {
          netFails = 0;
          if (r.status === 202 && r.headers.get(PENDING)) return sleep(POLL_GAP_MS).then(poll);
          if (r.status === 404) {
            // The held answer is gone (the server restarted or it expired). A read is simply read again; a write is never silently repeated.
            if (!unsafe && n < MAX_TRIES) return sleep(1000 * n).then(function () { return attempt(n + 1); });
            return synth(503, "The server restarted while that was running, so its answer is gone. Reload to see where things stand.");
          }
          return failureOf(r).then(function (f) {
            if (f && f.retry_safe && n < MAX_TRIES) return sleep(2000 * n * n).then(function () { return attempt(n + 1); });
            return r;
          });
        }, function (e) {
          if (isAbort(e)) throw e;
          // A dropped poll (a phone changing network) is not the end of the work: keep asking, spaced out.
          netFails += 1;
          return sleep(Math.min(8000, 1000 * netFails)).then(poll);
        });
      }
      return poll();
    }
    return attempt(1);
  };
  window.__orwellPendingResult = { pollPrefix: POLL, maxTries: MAX_TRIES };
})();

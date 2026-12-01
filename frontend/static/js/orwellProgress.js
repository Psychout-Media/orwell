// OrwellProgress (ORW-1204) - THE shared front-end status component for every wait the player can hit.
//
// One line of status, always honest about what the page is doing:
//   working      visible the instant start() runs (synchronous DOM write, so well inside 300 ms)
//   stage        the server named the stage ("Building your cast 9/15", "The house is reacting")
//   slow         no new progress for `slowMs`: "This is taking longer than usual", with a button
//   queued       the message is held, not lost ("Queued - it goes out when the connection is back")
//   reconnecting the link dropped (offline, or the server restarted): "Reconnecting..."
//   error        a plain error with a Retry button; never a silent spinner or nothing
//
// Stage events (the small stable schema the server sends, see src/stage_events.py):
//   { type: "stage", v: 1, job: "cast"|"turn"|"recap"|..., stage: "<id>", label?: "<text>", n?: <int>, of?: <int>,
//     state?: "running"|"done"|"error", message?: "<plain error text>" }
// fromEvent(evt) applies one to a controller. The status line is a role=status / aria-live=polite region; the
// error state switches to role=alert / aria-live=assertive. No deps; fails open (a DOM problem never breaks the page).
(function () {
  "use strict";

  var SCHEMA_V = 1;
  var DEFAULT_SLOW_MS = 20000;
  var CSS_ID = "orwell-progress-css";
  var _ctrls = {};

  function ensureCss() {
    if (document.getElementById(CSS_ID) || !document.head) return;
    var s = document.createElement("style");
    s.id = CSS_ID;
    s.textContent =
      ".op-status{display:flex;align-items:center;gap:.7rem;margin:.4rem 0;padding:.55rem .8rem;border:1px solid var(--border,#355a66);border-radius:10px;" +
      "background:color-mix(in srgb,var(--panel,#111) 92%,var(--brand-color,var(--red,#e06c75)) 8%);color:var(--fg,#9cdef2);font-family:var(--mono,monospace);font-size:.82rem;line-height:1.4}" +
      ".op-status .op-dot{flex:0 0 auto;width:.7rem;height:.7rem;border-radius:50%;background:var(--brand-color,var(--red,#e06c75));animation:op-pulse 1.4s ease-in-out infinite}" +
      ".op-status .op-body{flex:1 1 auto;min-width:0}.op-status .op-text{font-weight:600}.op-status .op-sub{display:block;opacity:.7;font-size:.76rem;margin-top:.1rem}" +
      ".op-status .op-btn{flex:0 0 auto;min-height:44px;min-width:44px;padding:.3rem .8rem;border:1px solid var(--border,#355a66);border-radius:8px;background:transparent;color:inherit;font:inherit;cursor:pointer}" +
      ".op-status[data-state=slow] .op-dot,.op-status[data-state=queued] .op-dot{background:var(--warn,#e5c07b)}" +
      ".op-status[data-state=error]{border-color:var(--accent-error,#e06c75)}.op-status[data-state=error] .op-dot{background:var(--accent-error,#e06c75);animation:none}" +
      ".op-status[data-state=reconnecting] .op-dot{background:var(--warn,#e5c07b)}" +
      "@keyframes op-pulse{0%{opacity:1}50%{opacity:.35}100%{opacity:1}}" +
      "@media (prefers-reduced-motion:reduce){.op-status .op-dot{animation:none}}";
    document.head.appendChild(s);
  }

  // The one status strip above the composer (created on first use) every non-window wait shares.
  function defaultHost() {
    var h = document.getElementById("orwell-progress-host");
    if (h) return h;
    h = document.createElement("div");
    h.id = "orwell-progress-host";
    var msg = document.getElementById("message");
    var anchor = msg && (msg.closest("form") || msg.parentElement);
    if (anchor && anchor.parentNode) anchor.parentNode.insertBefore(h, anchor);
    else if (document.body) document.body.appendChild(h);
    return h;
  }

  function resolveHost(h) {
    try {
      if (h === "default" || h == null) return defaultHost();
      if (typeof h === "function") h = h();
      if (typeof h === "string") h = document.querySelector(h);
      return h || null;
    } catch (_) { return null; }
  }

  // "Building your cast" + n/of -> "Building your cast 9/15". Pure; the one place a stage event becomes text.
  function stageText(evt) {
    if (!evt || typeof evt !== "object") return "";
    var t = typeof evt.label === "string" && evt.label ? evt.label : "";
    if (!t && typeof evt.stage === "string") t = evt.stage.replace(/[-_.]+/g, " ");
    var n = Number(evt.n), of = Number(evt.of);
    if (t && isFinite(n) && isFinite(of) && of > 0) t += " " + Math.max(0, Math.min(n, of)) + "/" + of;
    return t;
  }

  function isStageEvent(evt) {
    return !!evt && typeof evt === "object" && evt.type === "stage" && typeof evt.stage === "string" && evt.stage.length > 0;
  }

  function create(opts) {
    opts = opts || {};
    var id = opts.id || "progress";
    if (_ctrls[id]) return _ctrls[id];
    // __OP_SLOW_MS is a test hook only (a browser test shortens every slow limit so "slow" is reachable in a second); never set by the app.
    var slowMs = (window.__OP_SLOW_MS > 0) ? window.__OP_SLOW_MS : (opts.slowMs > 0 ? opts.slowMs : DEFAULT_SLOW_MS);
    var el = null, state = "idle", label = "", sub = "", slowTimer = null, retryFn = opts.onRetry || null, retryLabel = opts.retryLabel || "Retry";
    var lastText = "", heldState = null;

    function mount() {
      ensureCss();
      var host = resolveHost(opts.host) || document.body;
      if (!host) return false;
      if (el && el.parentNode === host) return true;
      if (el && el.parentNode) el.parentNode.removeChild(el);
      el = document.createElement("div");
      el.className = "op-status";
      if (opts.elementId) el.id = opts.elementId;
      el.setAttribute("data-op-id", id);
      el.setAttribute("role", "status");
      el.setAttribute("aria-live", "polite");
      host.appendChild(el);
      return true;
    }

    function paint(btnLabel, btnFn) {
      try {
        if (!mount()) return;
        var err = state === "error";
        el.setAttribute("data-state", state);
        el.setAttribute("role", err ? "alert" : "status");
        el.setAttribute("aria-live", err ? "assertive" : "polite");
        el.textContent = "";
        var dot = document.createElement("span"); dot.className = "op-dot"; dot.setAttribute("aria-hidden", "true");
        var body = document.createElement("span"); body.className = "op-body";
        var tx = document.createElement("span"); tx.className = "op-text"; tx.textContent = label;
        body.appendChild(tx);
        if (sub) { var sb = document.createElement("span"); sb.className = "op-sub"; sb.textContent = sub; body.appendChild(sb); }
        el.appendChild(dot); el.appendChild(body);
        if (btnFn) {
          var b = document.createElement("button"); b.type = "button"; b.className = "op-btn"; b.setAttribute("data-op-retry", "1");
          b.textContent = btnLabel || "Retry";
          b.addEventListener("click", function () { try { btnFn(); } catch (_) {} });
          el.appendChild(b);
        }
      } catch (_) { /* fail open */ }
    }

    function armSlow() {
      if (slowTimer) clearTimeout(slowTimer);
      slowTimer = setTimeout(function () {
        slowTimer = null;
        if (state !== "working" && state !== "stage") return;
        state = "slow";
        sub = "This is taking longer than usual.";
        paint(retryFn ? retryLabel : "Reload", retryFn || function () { try { location.reload(); } catch (_) {} });
      }, slowMs);
    }
    function clearSlow() { if (slowTimer) { clearTimeout(slowTimer); slowTimer = null; } }

    var c = {
      id: id,
      state: function () { return state; },
      text: function () { return label; },
      element: function () { return el; },
      start: function (text) {
        state = "working"; label = text || opts.label || "Working..."; sub = opts.sub || ""; lastText = label;
        paint(); armSlow(); return c;
      },
      // A named stage. New text or a new count counts as progress and re-arms the slow limit.
      stage: function (evtOrText) {
        var text = typeof evtOrText === "string" ? evtOrText : stageText(evtOrText);
        if (!text) return c;
        var changed = text !== lastText || state !== "stage";
        lastText = text; label = text; state = "stage"; sub = "";
        paint(); if (changed) armSlow(); return c;
      },
      queued: function (text) {
        clearSlow(); state = "queued"; label = text || "Queued - it goes out when the connection is back."; sub = ""; paint(); return c;
      },
      reconnecting: function (text) {
        if (state !== "reconnecting") heldState = { state: state, label: label };
        clearSlow(); state = "reconnecting"; label = text || "Reconnecting..."; sub = "Your turn picks up where it left off."; paint(); return c;
      },
      // The link is back: show what was showing before, with the slow limit re-armed.
      reconnected: function () {
        if (state !== "reconnecting") return c;
        var h = heldState || { state: "working", label: opts.label || "Working..." };
        heldState = null; state = h.state === "stage" ? "stage" : "working"; label = h.label; sub = ""; paint(); armSlow(); return c;
      },
      fail: function (message, o) {
        o = o || {};
        clearSlow(); state = "error"; label = message || "Something went wrong."; sub = "";
        var fn = o.onRetry || retryFn;
        if (o.onRetry) retryFn = o.onRetry;
        paint(o.retryLabel || retryLabel, fn || function () { try { location.reload(); } catch (_) {} }); return c;
      },
      done: function () {
        clearSlow(); state = "idle"; heldState = null;
        try { if (el && el.parentNode) el.parentNode.removeChild(el); } catch (_) {}
        el = null; return c;
      },
      destroy: function () { c.done(); delete _ctrls[id]; },
    };
    _ctrls[id] = c;
    return c;
  }

  // Apply one server stage event to a controller (starting it if idle). Unknown or malformed events are ignored.
  function fromEvent(ctrl, evt) {
    if (!ctrl || !isStageEvent(evt)) return false;
    if (evt.state === "done") { ctrl.done(); return true; }
    if (evt.state === "error") { ctrl.fail(typeof evt.message === "string" && evt.message ? evt.message : "Something went wrong."); return true; }
    ctrl.stage(evt); return true;
  }

  // Run an async job under a status line: visible at once, done on success, a plain error with Retry on failure.
  function run(fn, opts) {
    opts = opts || {};
    var c = create({ id: opts.id || "run", host: opts.host, label: opts.label, slowMs: opts.slowMs, onRetry: null });
    function attempt() {
      c.start(opts.label);
      var p;
      try { p = Promise.resolve(fn(c)); } catch (e) { p = Promise.reject(e); }
      return p.then(function (v) { c.done(); return v; }, function (e) {
        c.fail(opts.errorText || "That didn't work.", { onRetry: attempt });
        throw e;
      });
    }
    return attempt();
  }

  // The browser dropping off the network is a reconnect for every active status line; coming back restores it.
  try {
    window.addEventListener("offline", function () { Object.keys(_ctrls).forEach(function (k) { var c = _ctrls[k]; var s = c.state(); if (s !== "idle" && s !== "error") c.reconnecting(); }); });
    window.addEventListener("online", function () { Object.keys(_ctrls).forEach(function (k) { _ctrls[k].reconnected(); }); });
  } catch (_) {}

  window.OrwellProgress = {
    SCHEMA_V: SCHEMA_V,
    create: create,
    defaultHost: defaultHost,
    get: function (id) { return _ctrls[id] || null; },
    fromEvent: fromEvent,
    isStageEvent: isStageEvent,
    stageText: stageText,
    run: run,
    _reset: function () { Object.keys(_ctrls).forEach(function (k) { _ctrls[k].destroy(); }); },
  };
})();

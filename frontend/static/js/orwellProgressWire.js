// OrwellProgressWire (ORW-1204) - connects the shared OrwellProgress status line to the live game turn. It only OBSERVES: it
// wraps the public send calls and listens to the chat frames; it never changes what is sent, in what order, or what is rendered.
//   send/click   -> "Sending..." at once (reconnecting if the socket is mid-reconnect)
//   ack          -> "Waiting for the house..." (the server's own stage frames then name the stage)
//   first reply  -> cleared (the reply is the progress); `done` -> cleared
//   ack timeout  -> "not confirmed yet, checking" (queued, never lost); other send failure -> plain error + Retry
//   socket drop / restart -> "Reconnecting..." until it is back; a gone run -> error with Retry
(function () {
  "use strict";
  var P = window.OrwellProgress;
  if (!P) return;
  var ctrl = null, watch = null, started = false;

  function retrySend() {
    try {
      var box = document.getElementById("message");
      var btn = document.querySelector(".send-btn");
      if (box && box.value && box.value.trim() && btn && btn.getAttribute("data-mode") !== "streaming") { ctrl.done(); btn.click(); return; }
      ctrl.done(); if (box) box.focus();
    } catch (_) {}
  }
  function c() {
    if (!ctrl) ctrl = P.create({ id: "turn", host: "default", label: "Sending...", slowMs: 25000 });
    return ctrl;
  }
  function stopWatch() { if (watch) { clearInterval(watch); watch = null; } }
  function startWatch() {
    stopWatch();
    watch = setInterval(function () {
      try {
        if (!ctrl || ctrl.state() === "idle" || ctrl.state() === "error") { stopWatch(); return; }
        var ws = window.OrwellWs;
        var re = !!(ws && ws.isReconnecting && ws.isReconnecting());
        if (re && ctrl.state() !== "reconnecting") ctrl.reconnecting("Reconnecting...");
        else if (!re && ctrl.state() === "reconnecting") ctrl.reconnected();
      } catch (_) {}
    }, 400);
  }

  function begin() {
    started = true;
    var cc = c();
    var ws = window.OrwellWs;
    cc.start("Sending...");
    if (ws && ws.isReconnecting && ws.isReconnecting()) cc.reconnecting("Reconnecting...");
    startWatch();
  }
  function wrapSend(name) {
    var ws = window.OrwellWs;
    if (!ws || typeof ws[name] !== "function" || ws[name]._opWrapped) return;
    var orig = ws[name];
    var w = function () {
      try { begin(); } catch (_) {}
      var p = orig.apply(this, arguments);
      try {
        Promise.resolve(p).then(function () { try { if (ctrl && ctrl.state() !== "idle") ctrl.stage("Waiting for the house..."); } catch (_) {} },
          function (err) {
            try {
              var code = err && err.code;
              if (code === "ws-ack-timeout") ctrl.queued("Your message is sent but not confirmed yet - checking.");
              else ctrl.fail("Your message didn't go through. Your text is still in the box.", { onRetry: retrySend });
            } catch (_) {}
          });
      } catch (_) {}
      return p;
    };
    w._opWrapped = true;
    ws[name] = w;
  }

  function onChatFrame(frame) {
    try {
      var d = (frame && frame.d) || {};
      if (!started || !ctrl || ctrl.state() === "idle") return;
      if (P.isStageEvent(d)) { P.fromEvent(ctrl, d); if (d.state !== "error" && d.state !== "done") startWatch(); return; }
      if (d.done) { ctrl.done(); started = false; return; }
      if (d.event === "error") { ctrl.fail(typeof d.message === "string" && d.message ? d.message : "The house hit a problem with that turn.", { onRetry: retrySend }); return; }
      if (typeof d.delta === "string" && !d.thinking) { ctrl.done(); started = false; }
    } catch (_) {}
  }

  function attach() {
    var ws = window.OrwellWs;
    if (!ws) return false;
    wrapSend("sendTurnWhenLive"); wrapSend("sendTurn");
    if (!attach._sub && ws.onFrame) { ws.onFrame("chat", onChatFrame); attach._sub = true; }
    return true;
  }
  if (!attach()) window.addEventListener("orwell:ws-ready", attach, { once: true });
  // A restart that lost the run: the socket layer announces it; say so plainly and offer Retry.
  window.addEventListener("orwell:ws-resync", function () {
    try { if (ctrl && ctrl.state() !== "idle" && started) ctrl.fail("The game restarted and this turn was interrupted.", { onRetry: retrySend }); } catch (_) {}
  });
  // ORW-1342: a server restart (deploy) on an open page, through the same status component. A drop of a live socket shows "Updating... reconnecting" on its own line (an idle
  // page has no turn line); the reconnect clears it - with "Updated - you're back" when the hello named a NEW build, and one quiet line for a player who returns after an update.
  var rctrl = null, updated = null, rTimer = null;
  function rc() { if (!rctrl) rctrl = P.create({ id: "restart", host: "default", label: "Updating... reconnecting", slowMs: 3600000 }); return rctrl; }
  function clearLater(ms) { if (rTimer) clearTimeout(rTimer); rTimer = setTimeout(function () { rTimer = null; try { if (rctrl) rctrl.done(); } catch (_) {} }, ms); }
  window.addEventListener("orwell:ws-dropped", function () {
    try {
      if (rTimer) { clearTimeout(rTimer); rTimer = null; }
      updated = null;
      rc().reconnecting("Updating... reconnecting");
    } catch (_) {}
  });
  window.addEventListener("orwell:ws-updated", function (e) {
    try {
      updated = (e && e.detail) || {};
      if (updated.returning) { rc().stage("The game was updated while you were away. Nothing was lost."); updated = null; clearLater(8000); }
    } catch (_) {}
  });
  window.addEventListener("orwell:ws-active", function () {
    try {
      if (!rctrl || rctrl.state() !== "reconnecting") return;
      if (updated) { rc().stage("Updated - you're back."); updated = null; clearLater(4000); }
      else rctrl.done();
    } catch (_) {}
  });
  // ORW-721: the first connect has not opened after ~3 s (a slow or busy server): one quiet line through the same status component, so the player is not left in silence. It clears when the
  // socket opens, or when the verdict comes (the blocked-network banner then speaks).
  var cctrl = null;
  function cc() { if (!cctrl) cctrl = P.create({ id: "connect", host: "default", label: "Connecting...", slowMs: 3600000 }); return cctrl; }
  function clearConnect() { try { if (cctrl && cctrl.state() !== "idle") cctrl.done(); } catch (_) {} }
  window.addEventListener("orwell:ws-slow", function () { try { cc().reconnecting("I'm still connecting you to the game. It's slow this time; your message goes out as soon as it's up."); } catch (_) {} });
  window.addEventListener("orwell:ws-active", clearConnect);
  window.addEventListener("orwell:ws-blocked", clearConnect);
  window.addEventListener("orwell:ws-inactive", clearConnect);
  // ORW-1204: a message held in the send outbox (offline, or sent while a turn is in flight) shows as queued in the shared status line, never silently held.
  var octrl = null;
  window.addEventListener("orwell:outbox-changed", function (e) {
    try {
      var d = (e && e.detail) || {};
      if (!(d.count > 0)) { if (octrl) octrl.done(); return; }
      if (!octrl) octrl = P.create({ id: "outbox", host: "default", label: "Queued", slowMs: 3600000 });
      var txt = d.offline
        ? (d.count > 1 ? d.count + " messages queued - they go out when the connection is back." : "Message queued - it goes out when the connection is back.")
        : (d.count > 1 ? d.count + " messages queued - they go out when the current turn finishes." : "Message queued - it goes out when the current turn finishes.");
      octrl.queued(txt);
    } catch (_) {}
  });
  window.OrwellProgressWire = { _onChatFrame: onChatFrame, _begin: begin };
})();

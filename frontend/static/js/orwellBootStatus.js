// OrwellBootStatus (ORW-1204) - the boot wait (#app-loader) on the shared status component.
// The loader used to be a bare spinner. It now says "Loading the house...", admits when it is slow, and if the page cannot finish
// loading (the server is unreachable, or one of the page's own scripts failed to load) it STAYS up with a plain error and a Reload
// button instead of fading away onto a broken page. The inline loader timer in index.html keeps the loader up while failed().
(function () {
  "use strict";
  var P = window.OrwellProgress;
  var loader = document.getElementById("app-loader");
  if (!P || !loader) return;
  var failed = false;
  var ctrl = P.create({ id: "boot", host: function () { return document.getElementById("app-loader"); }, label: "Loading the house...", slowMs: 2500,
    onRetry: function () { try { location.reload(); } catch (_) {} }, retryLabel: "Reload" });
  ctrl.start("Loading the house...");
  function fail(msg) {
    if (failed || !document.getElementById("app-loader")) return;
    failed = true;
    try { loader.style.opacity = "1"; ctrl.fail(msg || "The page could not finish loading.", { onRetry: function () { location.reload(); }, retryLabel: "Reload" }); } catch (_) {}
  }
  // A script or stylesheet of the page itself that failed to load (resource errors do not bubble: capture on window).
  window.addEventListener("error", function (e) {
    try {
      var t = e && e.target;
      if (t && t !== window && (t.tagName === "SCRIPT" || t.tagName === "LINK") && /\/static\//.test(t.src || t.href || "")) fail("Part of the page didn't load. Check your connection and reload.");
    } catch (_) {}
  }, true);
  window.OrwellBoot = { fail: fail, done: function () { try { ctrl.destroy(); } catch (_) {} }, failed: function () { return failed; }, controller: ctrl };
  if (window.__orwellBootFailed) fail(window.__orwellBootFailed);
})();

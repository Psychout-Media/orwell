// ORW-1460 — one shared place for "this tab is signed out" (reset, expiry, sign-out elsewhere).
//
// Before: app.js wrapped fetch so a 401 bounced to /login (#914), but every in-flight game poll (deals, presence,
// night, room strip, retrospective, status panel, cast pin) still saw its own 401, threw "HTTP 401", reported it as a
// poll failure, and re-armed its timer. After a factory reset a still-open tab logged seven [fe-fail] lines in one burst.
//
// Now the FIRST non-auth 401 latches `win.__orwellSignedOut`, flushes the composer draft, leaves the #914 notice and
// goes to /login exactly once. From then on every non-auth fetch is held (a promise that never settles) so no poll
// runs again and none can fail; the page is already leaving. orwellReport.js reads the same latch, and treats any
// "HTTP 401" detail as a sign-out, not a failure. /api/auth/* calls always pass (they are how the login page works).
export function installSessionGuard(win) {
  const origFetch = win.fetch;
  const urlOf = (a) => { try { return String(a && a.url ? a.url : a); } catch (_) { return ''; } };
  win.fetch = async function (...args) {
    const isAuth = urlOf(args[0]).includes('/api/auth/');
    const onLogin = String((win.location && win.location.pathname) || '').startsWith('/login');
    if (win.__orwellSignedOut && !isAuth && !onLogin) return new Promise(() => {});
    const res = await origFetch.apply(this, args);
    if (res.status === 401 && !isAuth && !onLogin && !win.__orwellSignedOut) {
      win.__orwellSignedOut = true;
      try { win._orwellComposerDraftFlush && win._orwellComposerDraftFlush(); } catch (_) {}
      try { win.sessionStorage.setItem('orwell-session-expired-notice', String(Date.now())); } catch (_) {}
      win.location.href = '/login';
    }
    return res;
  };
}

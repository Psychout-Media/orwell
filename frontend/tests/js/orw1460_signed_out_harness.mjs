// ORW-1460: drives static/js/sessionGuard.js + static/js/orwellReport.js with a fake browser. Prints one JSON line.
import fs from 'node:fs';
import vm from 'node:vm';
const dir = process.argv[2];
const { installSessionGuard } = await import(dir + '/sessionGuard.js');
const out = {};

function fakeWin(path, status) {
  const calls = [];
  const w = {
    location: { pathname: path, href: path },
    sessionStorage: { items: {}, setItem(k, v) { this.items[k] = v; } },
    fetch: async (url) => { calls.push(String(url)); return { status: status(String(url)), ok: status(String(url)) === 200 }; },
  };
  w.flushes = 0; w._orwellComposerDraftFlush = () => { w.flushes++; };
  return { w, calls };
}
const settled = (p) => Promise.race([p.then(() => 'settled'), new Promise((r) => setTimeout(() => r('held'), 30))]);

// 1. seven polls in flight when the session dies: all get 401, one redirect, one notice, one flush.
{
  const { w, calls } = fakeWin('/', () => 401);
  let hrefSets = 0, href = '/';
  Object.defineProperty(w.location, 'href', { get: () => href, set: (v) => { hrefSets++; href = v; } });
  installSessionGuard(w);
  const urls = ['state', 'whereabouts', 'roster', 'status', 'recap', 'night', 'deals'].map((n) => '/api/orwell/' + n);
  const rs = await Promise.all(urls.map((u) => w.fetch(u)));
  out.burst = { statuses: rs.map((r) => r.status), hrefSets, href, latched: w.__orwellSignedOut === true, flushes: w.flushes, notice: !!w.sessionStorage.items['orwell-session-expired-notice'] };
  // 2. the next poll tick after the latch never reaches the network and never settles (so it cannot fail or re-arm).
  const before = calls.length;
  out.afterLatch = { state: await settled(w.fetch('/api/orwell/state')), networkCalls: calls.length - before };
  // 3. auth endpoints still pass through.
  out.authPasses = { state: await settled(w.fetch('/api/auth/login')), networkCalls: calls.length - before };
}
// 4. a healthy session is untouched.
{
  const { w, calls } = fakeWin('/', () => 200);
  installSessionGuard(w);
  const r = await w.fetch('/api/orwell/state');
  out.healthy = { status: r.status, latched: !!w.__orwellSignedOut, calls: calls.length };
}
// 5. on /login nothing latches and nothing redirects.
{
  const { w } = fakeWin('/login', () => 401);
  installSessionGuard(w);
  await w.fetch('/api/orwell/state');
  out.onLogin = { latched: !!w.__orwellSignedOut, href: w.location.href };
}

// 6. orwellReport.js: a 401 is not a failure; a latched tab reports nothing; a real failure still reports.
function loadReport(latched) {
  const beacons = [];
  const win = { __orwellSignedOut: latched };
  const ctx = { window: win, Date, Blob, JSON, String, Math, console, setTimeout,
    navigator: { sendBeacon: (u, b) => { beacons.push(u); return true; } }, fetch: () => ({ catch() {} }) };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(dir + '/orwellReport.js', 'utf8'), ctx);
  return { report: win.OrwellReport, beacons };
}
{
  const a = loadReport(false);
  a.report.fail('deals', 'state-poll', new Error('HTTP 401'));
  a.report.fail('night', 'state-poll', 'Error: HTTP 401');
  const after401 = a.beacons.length;
  a.report.fail('deals', 'state-poll', new Error('HTTP 500'));
  const b = loadReport(true);
  b.report.fail('deals', 'state-poll', new Error('HTTP 500'));
  out.report = { after401, after500: a.beacons.length, latchedSilent: b.beacons.length };
}
console.log(JSON.stringify(out));

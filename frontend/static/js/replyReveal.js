// ORW-1385: the progressive reveal of a checked game reply.
//
// A game reply is held server-side until it passes the checks (ORW-1235) and then lands in ONE delta. This module only changes how that already-checked text
// is PAINTED: it feeds the renderer a growing word-boundary prefix of the final text instead of the whole text at once, so the reply feels like it streams.
// It never changes what is shown: every painted text is an exact prefix of the final text, and the last paint is the final text itself.
//
// Pure and dependency-free (clock, timer and paint are injected) so it is unit-tested under node and driven by chatWsSplice in the browser.

// Owner-tunable defaults (Kevin 2026-12-01: 40-60 words a second, a few seconds at most). One place to change them.
export const REVEAL_MS_PER_WORD = 20;       // 50 words a second
export const REVEAL_MAX_MS = 2500;          // a long reply speeds up so the reveal ends in about this long
export const REVEAL_BURST_MIN_CHARS = 160;  // a delta smaller than this is real streaming (hold off): painted at once, as before
const TICK_MS = 16;

function wordEnds(text) {
  const ends = [];
  const re = /\S+/g;
  let m;
  while ((m = re.exec(text)) !== null) ends.push(m.index + m[0].length);
  return ends;
}

/**
 * opts.apply(text)        paint this text (the caller's renderer)
 * opts.onTarget(text)     optional: the full target text, at the start and whenever it grows during a reveal (the screen-reader copy)
 * opts.onEnd()            optional: the reveal ended (finished, skipped); the screen-reader copy and aria-hidden are removed here
 * opts.instant()          optional: true when no animation may run (reduced motion, hidden tab)
 * opts.now / setTimer / clearTimer   injectable clock
 */
export function createReveal(opts) {
  const apply = opts.apply;
  const now = opts.now || (() => (typeof performance !== 'undefined' ? performance.now() : Date.now()));
  const setT = opts.setTimer || ((f, ms) => setTimeout(f, ms));
  const clearT = opts.clearTimer || ((h) => clearTimeout(h));
  const msPerWord = opts.msPerWord || REVEAL_MS_PER_WORD;
  const maxMs = opts.maxMs || REVEAL_MAX_MS;
  const minChars = opts.burstMinChars || REVEAL_BURST_MIN_CHARS;

  let target = '';
  let painted = 0;       // chars of `target` painted so far
  let pos = 0;           // words revealed (fractional)
  let last = 0;
  let deadline = 0;      // when a long reply must be fully shown
  let timer = null;
  let running = false;
  let ends = [];
  let endsFor = '';
  const waiters = [];

  function boundaries() {
    if (endsFor !== target) { ends = wordEnds(target); endsFor = target; }
    return ends;
  }
  function finish() {
    if (timer !== null) { clearT(timer); timer = null; }
    const was = running;
    running = false;
    if (painted !== target.length || was) { painted = target.length; apply(target); }
    if (was) {
      if (opts.onEnd) { try { opts.onEnd(); } catch (_) { /* best-effort a11y cleanup */ } }
      const ws = waiters.splice(0);
      ws.forEach((f) => { try { f(); } catch (_) { /* one waiter never blocks the rest */ } });
    }
  }
  function tick() {
    timer = null;
    if (!running) return;
    if (opts.instant && opts.instant()) { finish(); return; }
    const t = now();
    const b = boundaries();
    const pending = b.length - pos;
    const rate = Math.max(1 / msPerWord, pending / Math.max(deadline - t, TICK_MS));   // words per ms: the base pace, faster when the backlog would overrun the deadline
    pos += Math.max(0, t - last) * rate;
    last = t;
    const k = Math.floor(pos);
    if (k >= b.length) { finish(); return; }
    const end = k > 0 ? b[k - 1] : 0;
    if (end > painted) { painted = end; apply(target.slice(0, end)); }
    timer = setT(tick, TICK_MS);
  }

  return {
    /** The full reply text so far. `animate` false (history, reload, reconnect) paints at once. Returns true when a reveal is running. */
    update(text, animate) {
      const grew = text !== target;
      const prefixOk = text.startsWith(target.slice(0, painted));
      target = text;
      if (running) {
        if (!prefixOk) { finish(); return false; }   // the text was REPLACED, not extended: never show a stitched mix
        if (grew) {
          deadline = Math.max(deadline, now() + maxMs);   // text added mid-reveal gets its own share of the cap
          if (opts.onTarget) opts.onTarget(target);
        }
        return true;
      }
      const fresh = target.length - painted;
      if (!animate || fresh < minChars || (opts.instant && opts.instant()) || !prefixOk) {
        painted = target.length; apply(target); return false;
      }
      running = true;
      last = now();
      deadline = last + maxMs;
      pos = boundaries().filter((e) => e <= painted).length;
      if (opts.onTarget) opts.onTarget(target);
      timer = setT(tick, TICK_MS);
      return true;
    },
    active() { return running; },
    /** Show the rest at once (Stop, click, key, hidden tab, a new run). */
    skip() { if (running) finish(); },
    /** Run `fn` when the reveal ends (now, if none is running). */
    whenEnded(fn) { if (!running) fn(); else waiters.push(fn); },
    /** Drop the timer without painting (the round is gone). Waiters are still released. */
    cancel() {
      if (timer !== null) { clearT(timer); timer = null; }
      if (running) { running = false; if (opts.onEnd) { try { opts.onEnd(); } catch (_) {} } waiters.splice(0).forEach((f) => { try { f(); } catch (_) {} }); }
    },
  };
}

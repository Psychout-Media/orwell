"""ORW-1385: a checked game reply is revealed progressively in the browser (it feels like streaming); nothing about what is checked or shown changes.

Scenarios (also on the card): the reveal runs at about 20 ms a word; a long reply speeds up so it ends in about 2.5 s; Stop / a click / a key / a hidden tab / a
new run shows the rest at once; reduced motion shows it at once; the text painted is always an exact prefix of the final text; small streamed deltas (hold
off) are painted at once, as before; the settle waits for the reveal. The pure module (replyReveal.js) is driven under node with a fake clock; the splice wiring
is pinned on its source; the real browser (desktop and phone) is `test_orw1385_reply_reveal_browser.py`. Roles only, no player text.
"""
import os
import shutil
import subprocess

import pytest

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(FRONTEND, "static", "js")

_HARNESS = r"""
const path = process.argv[1];
function assert(c, m) { if (!c) throw new Error("ASSERT: " + m); }
(async () => {
  const { createReveal, REVEAL_MS_PER_WORD, REVEAL_MAX_MS, REVEAL_BURST_MIN_CHARS } = await import(path);
  function rig(extra) {
    let t = 0, timers = [], paints = [], ended = 0, targets = [];
    const r = createReveal(Object.assign({
      apply: (x) => paints.push(x), onEnd: () => { ended++; }, onTarget: (x) => targets.push(x),
      now: () => t, setTimer: (f) => { timers.push(f); return timers.length; }, clearTimer: () => { timers = []; },
    }, extra || {}));
    return { r, paints, targets, get ended() { return ended; },
      advance(ms) { const end = t + ms; while (t < end) { t = Math.min(end, t + 16); const f = timers.shift(); if (f) f(); } },
      get t() { return t; } };
  }
  const words = (n) => Array.from({ length: n }, (_, i) => "word" + i).join(" ") + ".";
  const prefixOk = (paints, full) => paints.every((p, i) => full.startsWith(p) && (i === 0 || p.length >= paints[i - 1].length));

  { // 1: about 20 ms a word, word boundaries, exact prefixes, final paint is the whole text
    const full = words(30), g = rig();
    assert(full.length >= REVEAL_BURST_MIN_CHARS, "fixture is a burst");
    assert(g.r.update(full, true) === true, "a burst starts a reveal");
    assert(g.paints.length === 0, "nothing is painted before the first tick");
    g.advance(REVEAL_MS_PER_WORD * 10 + 16);
    const last = g.paints[g.paints.length - 1];
    const n = last.split(/\s+/).length;
    assert(n >= 9 && n <= 12, "about 10 words after ~10 word-times; got " + n);
    assert(/\S$/.test(last) && full.startsWith(last), "cut at a word end, a prefix of the final text");
    assert(g.r.active() && g.ended === 0, "still revealing");
    g.advance(2000);
    assert(!g.r.active() && g.ended === 1, "finished and ended once");
    assert(g.paints[g.paints.length - 1] === full, "the last paint is the exact final text");
    assert(prefixOk(g.paints, full), "every paint is a growing exact prefix");
  }
  { // 2: a long reply ends within about the cap
    const full = words(600), g = rig();
    g.r.update(full, true);
    g.advance(REVEAL_MAX_MS + 300);
    assert(!g.r.active(), "a 600-word reply is fully shown within the cap; t=" + g.t);
    assert(g.paints[g.paints.length - 1] === full && prefixOk(g.paints, full), "exact final text");
  }
  { // 3: skip shows the rest at once, waiters run after the final paint
    const full = words(80), g = rig(); let order = [];
    g.r.update(full, true); g.advance(100);
    g.r.whenEnded(() => order.push("waiter:" + g.paints[g.paints.length - 1].length));
    g.r.skip();
    assert(g.paints[g.paints.length - 1] === full, "skip paints everything");
    assert(order[0] === "waiter:" + full.length, "the waiter ran after the final paint: " + order);
    assert(!g.r.active() && g.ended === 1, "skip ends the reveal");
    g.r.skip(); assert(g.ended === 1, "a second skip is a no-op");
    let ran = false; g.r.whenEnded(() => { ran = true; }); assert(ran, "whenEnded with no reveal runs now");
  }
  { // 4: instant (reduced motion / hidden tab) and animate=false (history, reload): one paint, no reveal
    const full = words(80);
    let g = rig({ instant: () => true });
    assert(g.r.update(full, true) === false && g.paints.length === 1 && g.paints[0] === full && g.ended === 0, "reduced motion paints at once");
    g = rig();
    assert(g.r.update(full, false) === false && g.paints.length === 1 && g.paints[0] === full, "a replay paints at once");
    g = rig(); g.r.update(full, true); g.advance(50);
    g.r.update(full, true);   // same text again changes nothing
    let flip = false; g = rig({ instant: () => flip }); g.r.update(full, true); g.advance(50); flip = true; g.advance(32);
    assert(!g.r.active() && g.paints[g.paints.length - 1] === full, "a tab hidden mid-reveal ends it with the whole text");
  }
  { // 5: small streamed deltas (hold off) are painted at once, no added delay
    const g = rig(); let s = "";
    for (const piece of ["The ", "house ", "is quiet. ", "A door closes."]) { s += piece; assert(g.r.update(s, true) === false, "small delta, no reveal"); }
    assert(g.paints.length === 4 && g.paints[3] === s && g.ended === 0, "each delta painted as it came");
  }
  { // 6: the text grows during a reveal (a second chunk): it continues, never restarts, still prefix-exact
    const a = words(40), b = a + " " + words(40), g = rig();
    g.r.update(a, true); g.advance(200);
    const before = g.paints.length;
    assert(g.r.update(b, true) === true, "growth continues the reveal");
    g.advance(3000);
    assert(g.paints[g.paints.length - 1] === b && prefixOk(g.paints, b), "final text is the whole grown reply, all paints are prefixes");
    assert(g.paints.length > before, "kept painting");
  }
  { // 7: a REPLACED text (not an extension) never shows a stitched mix: the new text is painted whole
    const a = words(40), b = "Z" + words(40), g = rig();
    g.r.update(a, true); g.advance(200);
    assert(g.r.update(b, true) === false, "a replacement ends the reveal");
    assert(g.paints[g.paints.length - 1] === b, "the replacement is painted whole");
  }
  { // 8: the screen-reader hook sees the full target at the start
    const full = words(40), g = rig();
    g.r.update(full, true);
    assert(g.targets[0] === full, "onTarget carries the full text from the first moment");
  }
  { // 9: cancel drops the timer, releases waiters, paints nothing more
    const full = words(40), g = rig(); let ran = false;
    g.r.update(full, true); g.advance(100); const n = g.paints.length;
    g.r.whenEnded(() => { ran = true; }); g.r.cancel(); g.advance(500);
    assert(ran && g.paints.length === n && !g.r.active(), "cancel releases waiters and paints no more");
  }
  assert(REVEAL_MS_PER_WORD <= 25 && REVEAL_MAX_MS <= 3000, "owner's pace: 40+ words a second, a few seconds at most");
  console.log("OK");
})().catch((e) => { console.error(e); process.exit(1); });
"""


def test_the_reveal_module_behaves_per_the_scenarios_under_a_fake_clock():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    proc = subprocess.run([node, "-e", _HARNESS, "file://" + os.path.join(STATIC, "replyReveal.js")], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0 and "OK" in proc.stdout, f"node failed: {proc.stdout}\n{proc.stderr}"


def _splice():
    with open(os.path.join(STATIC, "chatWsSplice.js"), encoding="utf-8") as f:
        return f.read()


def test_the_splice_reveals_only_a_reply_somebody_waited_for_in_the_game_build_and_skips_on_the_player_acts():
    s = _splice()
    assert "from './replyReveal.js'" in s
    # a replay (no waiting spinner) is not animated; the decision is made from the first reply delta
    assert "round._waited" in s and "round._revealOk" in s
    # game build only, reduced motion and a hidden tab are instant
    body = s[s.index("function _revealAllowed"):]
    body = body[:body.index("\n}\n")]
    assert "data-game-build" in body and "prefers-reduced-motion: reduce" in body and "document.hidden" in body
    # screen readers: animated copy hidden, full-text copy present, both removed at the end
    assert "data-reveal-sr" in s or "revealSr" in s
    assert "aria-hidden" in s and "removeAttribute('aria-hidden')" in s
    # skip: Stop, a click/tap, a key, hidden tab, a new turn, a new run
    stop = s[s.index("export function _wsStopRound"):]
    assert "_wsSkipReveal()" in stop[:200]
    assert "_wsSkipReveal()" in s[s.index("export function _wsPinRound"):][:200]
    assert "_wsRound._reveal.skip()" in s[s.index("export function _onWsRunBoundary"):][:300]
    for ev in ("'keydown'", "'pointerdown'", "'visibilitychange'"):
        assert ev in s
    # the settle waits for the reveal; the reasoning channel is never paced
    done = s[s.index("if (d.done) {"):]
    assert "_reveal.active()" in done[:700] and "whenEnded" in done[:700]
    assert "!d.thinking && (round._revealOk" in s

#!/usr/bin/env python3
"""ORW-1494 measuring harness: which Liquid Glass layer costs the most frame time?

Boots the real front end (same recipe as perf_load.py), opens the conversation surface (with the House rail in
the page) in headless Chromium, and for each VARIANT neutralises ONE glass layer at measure time, then scrolls the
conversation and appends a few synthetic messages for a fixed number of frames. It reports frames, p50/p95/max frame
milliseconds (requestAnimationFrame deltas) and long tasks (PerformanceObserver 'longtask').

IMPORTANT: headless Chromium renders in SOFTWARE (no real GPU). These numbers are only useful for comparing the
variants against each other on the same machine; they are NOT real-GPU numbers and must not be read as what a player
sees. It is a measurement, not a gate: it always exits 0.

Nothing here touches the repo's assets: every neutraliser is injected into the live page after load (the sampler
variant blocks adaptiveGlass.js at the network layer for that page only). Output is numbers only, never page text.

Usage:  python3 scripts/glass_perf_probe.py [--viewport laptop|phone|tv] [--frames 240] [--out glass-perf.json] [--base URL]
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

VIEWPORTS = {"phone": (390, 844), "laptop": (1440, 900), "tv": (3840, 2160)}

HEADER = ("# glass_perf_probe (ORW-1494): headless SOFTWARE rendering, NOT real-GPU numbers; "
          "compare variants against each other on this machine only.")

# CSS/JS neutralisers, injected after load. Each touches ONLY its own layer.
_BLUR_CSS = "*, *::before, *::after { backdrop-filter: none !important; -webkit-backdrop-filter: none !important; }"
_MESH_CSS = ".glass-mesh-layer, .login-bg, .login-bg-gradient { display: none !important; }"
# Strip only the url(#filter) refraction token from backdrop-filter values (the blur/saturate stay), and hide the SVG host.
_SVG_JS = """
(() => {
  const strip = () => {
    const h = document.getElementById('orwell-liquid-glass-host');
    if (h) h.style.display = 'none';
    for (const el of document.querySelectorAll('*')) {
      const v = el.style && (el.style.backdropFilter || el.style.webkitBackdropFilter);
      if (v && v.indexOf('url(') >= 0) el.style.backdropFilter = v.replace(/url\\([^)]*\\)/g, '').trim() || 'none';
    }
  };
  strip();
  window.__probeStrip = setInterval(strip, 250);
})();
"""

LAYERS = ("backdrop-blur", "svg-refraction", "adaptive-sampler", "mesh-background")
# variant name -> layers switched off. The sampler is blocked by route (it must not load at all), the rest are injected.
VARIANTS = {
    "baseline": (),
    "no-backdrop-blur": ("backdrop-blur",),
    "no-svg-refraction": ("svg-refraction",),
    "no-adaptive-sampler": ("adaptive-sampler",),
    "no-mesh-background": ("mesh-background",),
    "all-off": LAYERS,
}
# The low-power path (lowPower.js) is deliberately not a variant: it is the product's own whole-effect switch, not a layer.

_INJECT_CSS = {"backdrop-blur": _BLUR_CSS, "mesh-background": _MESH_CSS}
_INJECT_JS = {"svg-refraction": _SVG_JS}
BLOCK_ROUTE = {"adaptive-sampler": "**/adaptiveGlass.js*"}


def injected_snippets(layers) -> dict:
    """The CSS and JS to inject for a layer set (pure; lets tests inspect exactly what runs in the page)."""
    return {"css": [_INJECT_CSS[l] for l in layers if l in _INJECT_CSS],
            "js": [_INJECT_JS[l] for l in layers if l in _INJECT_JS],
            "block": [BLOCK_ROUTE[l] for l in layers if l in BLOCK_ROUTE]}


def percentile(xs, q: float) -> float:
    """Linear-interpolated percentile, q in [0,1]; 0.0 for an empty list."""
    s = sorted(xs)
    if not s:
        return 0.0
    k = (len(s) - 1) * min(max(q, 0.0), 1.0)
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def summarise(frame_ms, long_tasks) -> dict:
    """frame_ms: rAF deltas in ms; long_tasks: list of durations in ms."""
    return {"frames": len(frame_ms), "p50_ms": round(percentile(frame_ms, 0.5), 2),
            "p95_ms": round(percentile(frame_ms, 0.95), 2), "max_ms": round(max(frame_ms, default=0.0), 2),
            "long_tasks": len(long_tasks), "long_task_total_ms": round(sum(long_tasks), 1)}


def rank_layers(results: dict) -> list:
    """Rank single-layer removals by how much p95 improved over baseline (largest first).

    results: variant name -> summary dict. Returns [(variant, p95_gain_ms)], excluding baseline and all-off."""
    base = results.get("baseline", {}).get("p95_ms")
    if base is None:
        return []
    out = [(n, round(base - r["p95_ms"], 2)) for n, r in results.items() if n not in ("baseline", "all-off") and "p95_ms" in r]
    return sorted(out, key=lambda t: (-t[1], t[0]))


MEASURE_JS = """
async ([frames]) => {
  const long = [];
  let po = null;
  try { po = new PerformanceObserver(l => { for (const e of l.getEntries()) long.push(e.duration); }); po.observe({type: 'longtask', buffered: false}); } catch (e) {}
  const host = document.getElementById('chat-history') || document.body;
  for (let i = 0; i < 40; i++) { const d = document.createElement('div'); d.className = 'message'; d.textContent = 'synthetic filler ' + i + ' lorem ipsum dolor sit amet '.repeat(8); host.appendChild(d); }
  const deltas = [];
  let last = performance.now(), n = 0;
  await new Promise(done => {
    const tick = (t) => {
      deltas.push(t - last); last = t; n++;
      host.scrollTop = (n * 17) % Math.max(1, host.scrollHeight - host.clientHeight);
      if (n % 30 === 0) { const d = document.createElement('div'); d.className = 'message'; d.textContent = 'streamed synthetic message ' + n; host.appendChild(d); }
      if (n < frames) requestAnimationFrame(tick); else done();
    };
    requestAnimationFrame(tick);
  });
  if (po) po.disconnect();
  return {frames: deltas.slice(1), long};
}
"""


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def boot_server(port: int) -> subprocess.Popen:
    env = dict(os.environ, ORWELL_GAME_BUILD="1", AUTH_ENABLED="false", LOCALHOST_BYPASS="true")
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(port)], cwd=ROOT, env=env,
                            stdout=open(f"/tmp/fe-glass-probe-{port}.log", "w"), stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    for _ in range(180):
        if proc.poll() is not None:
            raise RuntimeError("uvicorn exited early")
        try:
            urllib.request.urlopen(base + "/", timeout=2).read(1)
            return proc
        except Exception:  # noqa: BLE001
            time.sleep(1)
    proc.terminate()
    raise RuntimeError("the front end did not answer in 180 s")


def measure_variant(browser, base: str, size, layers, frames: int) -> dict:
    ctx = browser.new_context(viewport={"width": size[0], "height": size[1]})
    page = ctx.new_page()
    snip = injected_snippets(layers)
    for pat in snip["block"]:
        page.route(pat, lambda route: route.abort())
    page.goto(base + "/", wait_until="load")
    try:
        page.wait_for_selector("#chat-history", state="attached", timeout=30000)
    except Exception:  # noqa: BLE001
        pass
    page.wait_for_timeout(1500)
    for css in snip["css"]:
        page.add_style_tag(content=css)
    for js in snip["js"]:
        page.evaluate(js)
    page.wait_for_timeout(500)
    d = page.evaluate(MEASURE_JS, [frames])
    ctx.close()
    return summarise(d["frames"], d["long"])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--viewport", choices=sorted(VIEWPORTS), default="laptop")
    ap.add_argument("--frames", type=int, default=240)
    ap.add_argument("--out", default="glass-perf-probe.json")
    ap.add_argument("--base", default="", help="measure an already running front end instead of booting one")
    args = ap.parse_args()
    print(HEADER)
    proc = None
    results: dict = {}
    try:
        if args.base:
            base = args.base.rstrip("/")
        else:
            port = _free_port()
            proc = boot_server(port)
            base = f"http://127.0.0.1:{port}"
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            for name, layers in VARIANTS.items():
                results[name] = measure_variant(browser, base, VIEWPORTS[args.viewport], layers, args.frames)
                print(json.dumps({"variant": name, "viewport": args.viewport, **results[name]}))
            browser.close()
    except BaseException as e:  # noqa: BLE001  (a measurement never fails the build)
        print(f"[glass-perf-probe] could not measure: {type(e).__name__}: {e}", file=sys.stderr)
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except Exception:  # noqa: BLE001
                proc.kill()
    ranking = rank_layers(results)
    print(json.dumps({"ranking_by_p95_gain_ms": ranking}))
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump({"note": HEADER, "viewport": args.viewport, "results": results, "ranking": ranking}, fh, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())

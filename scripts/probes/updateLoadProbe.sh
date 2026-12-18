#!/usr/bin/env bash
# ORW-1475: what a player feels while an update BUILDS on the same box. Boots the real engine, pins it and the build to the same few cores (the production host had 8 cores and a load of 44-50 during
# an update on 2026-12-18), probes /health every 20 ms, and runs the update's own heavy build steps (a clean `npm ci` of the engine, its esbuild bundle, then `npm ci` + the vite build of /play)
# either at normal priority or through `lowprio` (nice 19 + the idle IO class, what deploy/orwell-update.sh now does). Prints the probe's p50 / p99 / max latency and the build's wall time.
# Usage: scripts/probes/updateLoadProbe.sh normal|lowprio [cores=2] [builds=1]   (builds = how many copies of the build run at once; the production load of 44-50 on 8 cores was about five times oversubscribed)      (run from the repo root, after `npm ci && npm run build`)
set -euo pipefail
MODE="${1:-normal}"; CORES="${2:-2}"; BUILDS="${3:-1}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT"
[[ -f dist/main.js ]] || { echo "build the engine first (npm run build)"; exit 2; }
CPUS="0-$((CORES-1))"; PORT="${PROBE_PORT:-18765}"; T="$(mktemp -d)"
trap 'kill "${ENG:-}" 2>/dev/null || true; rm -rf "$T"' EXIT
low() { if [[ "$MODE" == lowprio ]]; then ionice -c3 nice -n 19 "$@"; else "$@"; fi; }
ORWELL_DATA_DIR="$T/data" ORWELL_ENGINE_PORT="$PORT" ORWELL_EMBEDDINGS=fake taskset -c "$CPUS" node dist/main.js >"$T/engine.log" 2>&1 & ENG=$!
for _ in $(seq 100); do curl -fs "http://127.0.0.1:${PORT}/health" >/dev/null 2>&1 && break; sleep 0.2; done
# the update's build, in a scratch copy of the manifests: a clean engine install + bundle, then the /play install + build
mkdir -p "$T/b/web" && cp package.json package-lock.json "$T/b/" && cp -R src tsconfig.json "$T/b/" 2>/dev/null || true
cp -R frontend/web/. "$T/b/web/" 2>/dev/null || true; rm -rf "$T/b/web/node_modules" "$T/b/web/dist"
cat >"$T/build.sh" <<'B'
set -e
cd "$1/b"; npm ci --prefer-offline --ignore-scripts --no-audit --no-fund >/dev/null 2>&1 || true
npm run build >/dev/null 2>&1 || true
cd web; [ -f package.json ] && { npm ci --prefer-offline --ignore-scripts --no-audit --no-fund >/dev/null 2>&1; npm run build >/dev/null 2>&1; } || true
B
python3 - "$PORT" "$T" "$CPUS" "$MODE" "$BUILDS" <<'P' &
import sys, time, urllib.request, subprocess, os, statistics, json
port, t, cpus, mode, builds = sys.argv[1:6]; builds = int(builds)
os.sched_setaffinity(0, {int(c) for c in range(int(cpus.split('-')[1]) + 1)})
lat = []; stop = False
import threading
def probe():
    while not stop:
        t0 = time.perf_counter()
        try: urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=30).read(); ok = True
        except Exception: ok = False
        lat.append((time.perf_counter() - t0) * 1000 if ok else 30000.0); time.sleep(0.02)
th = threading.Thread(target=probe); th.start()
time.sleep(1.0)
import shutil
dirs = []
for i in range(builds):
    d = os.path.join(t, f"copy{i}"); shutil.copytree(os.path.join(t, "b"), os.path.join(d, "b"), symlinks=True); dirs.append(d)
t0 = time.time(); ps = []
for d in dirs:
    cmd = ["bash", os.path.join(t, "build.sh"), d]
    if mode == "lowprio": cmd = ["ionice", "-c3", "nice", "-n", "19"] + cmd
    ps.append(subprocess.Popen(cmd))
for q in ps: q.wait()
wall = time.time() - t0
stop = True; th.join()
lat.sort(); n = len(lat)
print(json.dumps({"mode": mode, "cores": cpus, "builds": builds, "build_wall_s": round(wall, 1), "probes": n, "p50_ms": round(lat[n // 2], 1), "p99_ms": round(lat[int(n * .99)], 1), "max_ms": round(lat[-1], 1), "over_1s": sum(1 for x in lat if x > 1000)}))
P
wait %2

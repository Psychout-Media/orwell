#!/usr/bin/env python3
"""ORW-1763: the front end's pre-push check, a plan that finishes in about ten minutes on a test runner and still catches what CI's FE lanes would.

Why not "the whole suite": the FE suite is ~19,100 tests. The non-browser lane (~18,400 tests) is cheap per test; the browser lane (~175 files, ~740 tests) is
~8,000 test-seconds, which CI spreads over fourteen runners (fe-browser-tests 1..14). On one runner the browser lane alone is ~45 min at the three workers a
real-stack browser run can take, so a helper who "runs the full suite" before a push waits close to an hour, and the runner's 45-minute guard kills the job.

The plan (printed, then run with --run):
  1. the WHOLE non-browser lane, exactly as CI's fe-unit runs it (-m "not browser", --timeout=120), at -n WORKERS. Many gates there are source pins that a
     keyword subset misses (CLAUDE.md, "Run the WHOLE FE suite"), so this part is never narrowed;
  2. the browser test files the change can reach: a changed browser test file, and every browser test file that names a changed front-end file (its path,
     its file name, or for a Python module its dotted or bare module name), run serial-per-file at -n 3 --dist loadgroup like CI;
  3. the harness lanes CI runs on shard 1 (scripts/live-run, scripts/rehearsal-kit, frontend/gateway/tests) when the change touches them.
No front-end change in the diff: nothing to run (CI's frontend lanes skip too). Output goes to a log file, never through a tail, so a slow or stuck run is
visible while it runs.

Temp files go to memory (/dev/shm) when it has room. Measured on the 16-core test runner (ORW-1763): one disk fsync there takes ~130 ms, and the remote script
points TMPDIR at the runner's disk, so the SQLite, update-script and fresh-start tests that take 0.02 s in CI took 40-120 s each (six of them: 98 s on disk,
3 s with TMPDIR on /dev/shm), and the non-browser lane took 23 minutes at -n 8 with two tests over the 120 s timeout.

Usage (from the repo root or frontend/):
  python3 frontend/scripts/fe_prepush.py                 # print the plan against origin/main
  python3 frontend/scripts/fe_prepush.py --run           # run it (on a runner: /home/ryne/orwell-locks/remote 'python3 frontend/scripts/fe_prepush.py --run')
  python3 frontend/scripts/fe_prepush.py --base HEAD~3 --workers 8 --log /path/to/log
  python3 frontend/scripts/fe_prepush.py --changed $(git diff --name-only origin/main...)   # where there is no .git (the remote script syncs without it)
Stdlib only."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time

FE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(FE)
TESTS = os.path.join(FE, "tests")
BROWSER_RX = re.compile(r"sync_playwright|async_playwright|pytest\.mark\.browser")
SHM = "/dev/shm"
SHM_MIN_FREE = 2 << 30        # leave the temp files on disk unless memory-backed /dev/shm has 2 GB free
BROWSER_WORKERS = 3          # CI's fe-browser-tests: three stacks per leg (ORW-414); more starve each other
HARNESS = {"scripts/live-run/": "../scripts/live-run", "scripts/rehearsal-kit/": "../scripts/rehearsal-kit", "frontend/gateway/": "gateway/tests"}


def changed_files(base: str) -> list[str]:
    """Files changed against the merge base with ``base``, plus uncommitted and untracked ones (a pre-push check sees the working tree)."""
    def git(*a: str) -> list[str]:
        r = subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True)
        return [ln.strip() for ln in r.stdout.splitlines() if ln.strip()] if r.returncode == 0 else []
    mb = (git("merge-base", base, "HEAD") or [base])[0]
    out = set(git("diff", "--name-only", mb)) | set(git("ls-files", "--others", "--exclude-standard"))
    return sorted(out)


def _needles(path: str) -> list[str]:
    """What a test file would say to reach a changed front-end file: its path below frontend/, its file name, and for Python its dotted and bare module names."""
    rel = path[len("frontend/"):] if path.startswith("frontend/") else path
    base = os.path.basename(rel)
    out = [rel, base]
    if rel.endswith(".py"):
        mod = rel[:-3].replace("/", ".")
        out += [mod, os.path.splitext(base)[0]]
    return list(dict.fromkeys(n for n in out if len(n) >= 4))   # a bare name under four letters ("ui", "app") would match everything


def browser_files() -> dict[str, str]:
    out = {}
    for name in sorted(os.listdir(TESTS)):
        if name.startswith("test_") and name.endswith(".py"):
            try:
                text = open(os.path.join(TESTS, name), encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            if BROWSER_RX.search(text):
                out[name] = text
    return out


def temp_dir() -> str | None:
    """A fresh directory under /dev/shm for TMPDIR, or None (no /dev/shm, too little room): the run then keeps the TMPDIR it was given."""
    try:
        st = os.statvfs(SHM)
    except OSError:
        return None
    if st.f_bavail * st.f_frsize < SHM_MIN_FREE:
        return None
    import tempfile
    return tempfile.mkdtemp(prefix="fe-prepush-", dir=SHM)


def plan(changed: list[str], workers: int) -> dict:
    fe = [p for p in changed if p.startswith("frontend/") or p == ".github/workflows/ci.yml"]
    harness = sorted({v for p in changed for k, v in HARNESS.items() if p.startswith(k)})
    if not fe and not harness:
        return {"frontend": False, "steps": [], "browser": [], "harness": [], "estimateMin": 0}
    br = browser_files()
    picked = set()
    for p in fe:
        if p.startswith("frontend/tests/") and os.path.basename(p) in br:
            picked.add(os.path.basename(p))
    needles = [n for p in fe if not p.startswith("frontend/tests/") for n in _needles(p)]
    for name, text in br.items():
        if any(n in text for n in needles):
            picked.add(name)
    try:
        dur = json.load(open(os.path.join(TESTS, "_ci_durations.json"), encoding="utf-8"))
    except (OSError, ValueError):
        dur = {}
    br_s = sum(float(dur.get(n, 60)) for n in picked)
    steps = []
    if fe:
        steps.append(["python3", "-m", "pytest", "tests/", "-m", "not browser", "-n", str(workers), "-q", "-p", "no:cacheprovider", "--timeout=120", "-rfE",
                      "--durations=25"])
    if picked:
        steps.append(["python3", "-m", "pytest", *("tests/" + n for n in sorted(picked)), "-n", str(BROWSER_WORKERS), "--dist", "loadgroup", "-q", "-p",
                      "no:cacheprovider", "--reruns", "1", "--timeout=300", "-rfE"])
    for h in harness:
        steps.append(["python3", "-m", "pytest", h, "-q", "-p", "no:cacheprovider", "--timeout=120", "-rfE"])
    # non-browser lane: ~70 worker-minutes (ORW-1763: 8 min 46 s at -n 8 on the 16-core runner with TMPDIR on /dev/shm); browser part: CI's measured file seconds over three workers
    est = (70 / max(1, workers) if fe else 0) + br_s / 60 / BROWSER_WORKERS
    return {"frontend": bool(fe), "steps": steps, "browser": sorted(picked), "harness": harness, "estimateMin": round(est, 1),
            "browserAll": len(br)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--workers", type=int, default=8, help="xdist workers for the non-browser lane (default 8: a 16-core, 7.8 GB runner)")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--changed", nargs="*", default=None, help="the changed paths (repo-relative), instead of asking git")
    ap.add_argument("--disk-tmp", action="store_true", help="keep TMPDIR as given (default: a fresh dir on /dev/shm when it has 2 GB free)")
    ap.add_argument("--log", default=None, help="log file (default: fe-prepush-<time>.log in the current directory)")
    a = ap.parse_args(argv)
    changed = a.changed if a.changed is not None else changed_files(a.base)
    if a.changed is None and not os.path.isdir(os.path.join(ROOT, ".git")) and not os.path.isfile(os.path.join(ROOT, ".git")):
        print("fe-prepush: no git checkout here; pass --changed <paths> (for example from `git diff --name-only origin/main...` where git is)")
        return 2
    p = plan(changed, a.workers)
    if not p["steps"]:
        print("fe-prepush: no front-end change against %s; CI's frontend lanes skip, nothing to run" % a.base)
        return 0
    print("fe-prepush: %d step(s), about %s min; browser files %d of %d%s" % (len(p["steps"]), p["estimateMin"], len(p["browser"]), p.get("browserAll", 0),
                                                                            (": " + ", ".join(p["browser"])) if p["browser"] else ""))
    for s in p["steps"]:
        print("  (cd frontend && " + " ".join(("'%s'" % x) if " " in x else x for x in s) + ")")
    if not a.run:
        return 0
    log = a.log or os.path.abspath("fe-prepush-%s.log" % time.strftime("%Y%m%d-%H%M%S"))
    print("fe-prepush: writing to " + log, flush=True)
    rc = 0
    env = dict(os.environ)
    tmp = None if a.disk_tmp else temp_dir()
    if tmp:
        env["TMPDIR"] = tmp
    print("fe-prepush: TMPDIR " + (tmp or env.get("TMPDIR") or "default"), flush=True)
    with open(log, "a", encoding="utf-8") as fh:
        for s in p["steps"]:
            t0 = time.time()
            fh.write("\n=== " + " ".join(s) + "\n")
            fh.flush()
            r = subprocess.run(s, cwd=FE, stdout=fh, stderr=subprocess.STDOUT, env=env)
            line = "=== exit %d in %.0f s: %s" % (r.returncode, time.time() - t0, " ".join(s[:6]))
            fh.write(line + "\n")
            print("fe-prepush: " + line, flush=True)
            rc = rc or r.returncode
    if tmp:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    print("fe-prepush: %s (log %s)" % ("green" if rc == 0 else "RED", log))
    return rc


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""ORW-1763: the front end's pre-push check, a plan that finishes in about ten minutes on a test runner: CI's whole non-browser FE lane, plus the browser files a change names.

Why not "the whole suite": the FE suite is ~19,100 tests. The non-browser lane (~18,400 tests) is cheap per test; the browser lane (~175 files, ~740 tests) is
~8,000 test-seconds, which CI spreads over fourteen runners (fe-browser-tests 1..14). On one runner the browser lane alone is ~45 min at the three workers a
real-stack browser run can take, so a helper who "runs the full suite" before a push waits close to an hour, and the runner's 45-minute guard kills the job.

The plan (printed, then run with --run):
  1. the WHOLE non-browser lane, exactly as CI's fe-unit runs it (-m "not browser", --timeout=120), at -n WORKERS. Many gates there are source pins that a
     keyword subset misses (CLAUDE.md, "Run the WHOLE FE suite"), so this part is never narrowed;
  2. the browser test files the change names: a changed browser test file, and every browser test file that names a changed front-end file (its path,
     its file name, or for a Python module its dotted or bare module name), run serial-per-file at -n 3 --dist loadgroup like CI. A changed shared test helper
     picks the browser files that name it; a changed frontend/tests/conftest.py picks them all. This is NOT all the browser coverage a change can need: browser
     tests load pages, so a static/ or templates/ change reaches many files that never name it. The plan says so when that happens; --all-browser runs every
     browser file (~45 min on one runner), otherwise CI's fourteen legs are the check;
  3. the harness lanes CI runs on shard 1 (scripts/live-run, scripts/rehearsal-kit, frontend/gateway/tests) when the change touches them.
Whether the non-browser lane runs is CI's own answer: ci/path-lanes.sh's `frontend` lane for the changed paths (it also runs for the engine files, deploy
scripts and docs the FE tests read); if that script cannot be run, the lane runs. No change that wakes CI's frontend lane: nothing to run. A git error (an
unknown base, no merge base) stops the check with exit 2; it is never read as "no change". Output goes to a log file, never through a tail, so a slow or stuck run is
visible while it runs.

Temp files go to memory (/dev/shm) when it has room. Measured on the 16-core test runner (ORW-1763): one disk fsync there takes ~130 ms, and the remote script
points TMPDIR at the runner's disk, so the SQLite, update-script and fresh-start tests that take 0.02 s in CI took 40-120 s each (six of them: 98 s on disk,
3 s with TMPDIR on /dev/shm), and the non-browser lane took 23 minutes at -n 8 with two tests over the 120 s timeout.

Usage (from the repo root or frontend/):
  python3 frontend/scripts/fe_prepush.py                 # print the plan against origin/main
  python3 frontend/scripts/fe_prepush.py --run           # run it (on a runner, pass --changed <paths>: the runner copy has no .git)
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
UI_PREFIXES = ("frontend/static/", "frontend/templates/")
# Loop-lag measures: they time what the app holds the event loop, and at -n 8 on a loaded box the GIL alone tips them over (12-20: a false red while
# CI, at -n 4 on its own runner, stayed green). They leave the parallel lane and run alone right after it, so the pre-push red stays a real one.
LOAD_SENSITIVE = ("tests/test_orw1493_predisplay_off_the_loop.py",)
HARNESS = {"scripts/live-run/": "../scripts/live-run", "scripts/rehearsal-kit/": "../scripts/rehearsal-kit", "frontend/gateway/": "gateway/tests"}


class GitError(RuntimeError):
    """A git call failed: the change set is unknown, which must never read as an empty one."""


def ci_frontend_lane(changed: list[str]) -> bool:
    """CI's own answer to "does fe-unit run for these paths" (ci/path-lanes.sh, as a pull request). Unknown (no bash, no script, an error): True."""
    if not changed:
        return False
    try:
        r = subprocess.run(["bash", os.path.join(ROOT, "ci", "path-lanes.sh")], input="\n".join(changed) + "\n", capture_output=True, text=True,
                           cwd=ROOT, env={**os.environ, "EVENT_NAME": "pull_request"}, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return True
    m = re.search(r"^frontend=(true|false)$", r.stdout, re.M) if r.returncode == 0 else None
    return True if m is None else m.group(1) == "true"


def changed_files(base: str) -> list[str]:
    """Files changed against the merge base with ``base``, plus uncommitted and untracked ones (a pre-push check sees the working tree)."""
    def git(*a: str) -> list[str]:
        r = subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True)
        if r.returncode != 0:
            raise GitError("git %s failed (exit %d): %s" % (" ".join(a), r.returncode, (r.stderr or r.stdout).strip()[:300]))
        return [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]
    mb = git("merge-base", base, "HEAD")[0]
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


def plan(changed: list[str], workers: int, all_browser: bool = False, lane=None) -> dict:
    lane = ci_frontend_lane if lane is None else lane
    fe_lane = lane(changed)
    fe = [p for p in changed if p.startswith("frontend/")]
    harness = sorted({v for p in changed for k, v in HARNESS.items() if p.startswith(k)})
    if not fe_lane and not harness:
        return {"frontend": False, "steps": [], "browser": [], "harness": [], "estimateMin": 0, "uiChanged": False}
    br = browser_files()
    picked = set(br) if all_browser or "frontend/tests/conftest.py" in fe else set()
    needles = []
    for p in fe:
        name = os.path.basename(p)
        if p.startswith("frontend/tests/"):
            if name in br:
                picked.add(name)
            elif name.endswith(".py") and not name.startswith("test_"):   # a shared helper (e.g. the WS turn driver): the browser files that import or name it
                needles += [n for n in (name, name[:-3]) if len(n) >= 4]
        else:
            needles += _needles(p)
    for name, text in br.items():
        if any(n in text for n in needles):
            picked.add(name)
    ui = any(p.startswith(UI_PREFIXES) for p in fe)
    try:
        dur = json.load(open(os.path.join(TESTS, "_ci_durations.json"), encoding="utf-8"))
    except (OSError, ValueError):
        dur = {}
    br_s = sum(float(dur.get(n, 60)) for n in picked)
    steps = []
    py = sys.executable or "python3"   # the interpreter that runs this script (the FE venv), never a bare python3 off PATH
    if fe_lane:
        steps.append([py, "-m", "pytest", "tests/", "-m", "not browser", "-n", str(workers), "-q", "-p", "no:cacheprovider", "--timeout=120", "-rfE",
                      "--durations=25", *("--ignore=" + t for t in LOAD_SENSITIVE)])
        steps.append([py, "-m", "pytest", *LOAD_SENSITIVE, "-m", "not browser", "-q", "-p", "no:cacheprovider", "--timeout=120", "-rfE"])
    if picked:
        steps.append([py, "-m", "pytest", *("tests/" + n for n in sorted(picked)), "-n", str(BROWSER_WORKERS), "--dist", "loadgroup", "-q", "-p",
                      "no:cacheprovider", "--reruns", "1", "--timeout=300", "-rfE"])
    for h in harness:
        steps.append([py, "-m", "pytest", h, "-q", "-p", "no:cacheprovider", "--timeout=120", "-rfE"])
    # non-browser lane: ~70 worker-minutes (ORW-1763: 8 min 46 s at -n 8 on the 16-core runner with TMPDIR on /dev/shm); browser part: CI's measured file seconds over three workers
    est = (70 / max(1, workers) if fe_lane else 0) + br_s / 60 / BROWSER_WORKERS
    return {"frontend": fe_lane, "steps": steps, "browser": sorted(picked), "harness": harness, "estimateMin": round(est, 1),
            "browserAll": len(br), "uiChanged": ui}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--workers", type=int, default=8, help="xdist workers for the non-browser lane (default 8: a 16-core, 7.8 GB runner)")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--changed", nargs="*", default=None, help="the changed paths (repo-relative), instead of asking git")
    ap.add_argument("--all-browser", action="store_true", help="run every browser test file (~45 min on one runner), not only the ones the change names")
    ap.add_argument("--disk-tmp", action="store_true", help="keep TMPDIR as given (default: a fresh dir on /dev/shm when it has 2 GB free)")
    ap.add_argument("--log", default=None, help="log file (default: fe-prepush-<time>.log in the current directory)")
    a = ap.parse_args(argv)
    if a.changed is None and not os.path.isdir(os.path.join(ROOT, ".git")) and not os.path.isfile(os.path.join(ROOT, ".git")):
        print("fe-prepush: no git checkout here; pass --changed <paths> (for example from `git diff --name-only origin/main...` where git is)")
        return 2
    try:
        changed = a.changed if a.changed is not None else changed_files(a.base)
    except GitError as e:
        print("fe-prepush: cannot tell what changed against %s, so nothing is claimed green: %s" % (a.base, e))
        return 2
    p = plan(changed, a.workers, all_browser=a.all_browser)
    if not p["steps"]:
        print("fe-prepush: no change that runs CI's frontend lane against %s; nothing to run" % a.base)
        return 0
    print("fe-prepush: %d step(s), about %s min; browser files %d of %d%s" % (len(p["steps"]), p["estimateMin"], len(p["browser"]), p.get("browserAll", 0),
                                                                            (": " + ", ".join(p["browser"])) if p["browser"] else ""))
    if p["uiChanged"] and len(p["browser"]) < p.get("browserAll", 0):
        print("fe-prepush: static/ or templates/ changed: browser tests load pages, so files that never name the change can still break; only the %d naming it "
              "run here (--all-browser runs all %d; otherwise CI's fe-browser-tests legs are the check)" % (len(p["browser"]), p.get("browserAll", 0)))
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

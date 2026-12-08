"""Front-end build version: a day-numbered release, stamped at deploy time.

Scheme (decision record docs/decisions/0026-day-numbered-release-versioning.md):

    version = "MAJOR.DAY.N"        e.g. 1.179.10

* ``MAJOR`` is the constant ``MAJOR_VERSION``, bumped by hand for a milestone.
* ``DAY`` is the number of days since Orwell's first day, counted from 1: the
  first commit on main (2026-06-07, America/Phoenix) is day 1. It uses the commit's
  committer date in America/Phoenix (a fixed UTC-7, no DST).
* ``N`` is the 1-based position of that commit among the first-parent commits of
  main on that same day.

Main is linear through the merge queue, so walking its first-parent history
oldest to newest the pair (DAY, N) only ever goes up, and a hand bump of MAJOR
cannot lower it. The day uses a running maximum along the chain, so even a commit
whose clock ran behind its parent cannot make the number go backwards. The old
scheme mirrored the PR number, and PRs merge out of order, which is why it did
go backwards.

The number is computed at DEPLOY time (``deploy/orwell-update.sh`` fetches
enough real history first) and stamped into ``frontend/BUILD_INFO.json``; the
running app reads that stamp. A stamp whose commit is not the checkout's HEAD is
ignored (a revert or a hand checkout). With no usable stamp the app computes from
git when the history is complete, reports ``MAJOR.DAY.0`` (N unknown) on a shallow
checkout, and ``FALLBACK_VERSION`` when there is no git.

``build`` stays the short commit SHA: the page shell's stale-reload check
(ORW-203) compares it, so it must change on every deploy.

The module is stdlib-only and runnable as a script, which is how the updater
uses it (``python3 orwell_version.py compute|live ...``).
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

FALLBACK_VERSION = "0.0.0"

# Bump by hand for a milestone; DAY never goes down, so the version still only rises.
MAJOR_VERSION = 1

# Orwell's first day (the first commit on main, America/Phoenix) is day 1.
EPOCH_DAY = _dt.date(2026, 6, 7)

# America/Phoenix is UTC-7 all year (Arizona observes no DST).
PHOENIX_OFFSET_SECONDS = -7 * 3600

# Repo root = frontend/src/orwell_version.py -> frontend/ -> repo root.
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
STAMP_RELPATH = Path("frontend") / "BUILD_INFO.json"

_VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")

Commit = Tuple[str, int]  # (sha, committer epoch seconds)


# ── pure helpers ─────────────────────────────────────────────────────────────

def phoenix_day(epoch: int) -> _dt.date:
    """The America/Phoenix calendar date of a UTC epoch."""
    return (_dt.datetime(1970, 1, 1) + _dt.timedelta(seconds=epoch + PHOENIX_OFFSET_SECONDS)).date()


def day_number(day: _dt.date) -> int:
    """Days since Orwell's first day, with the first day as day 1."""
    return (day - EPOCH_DAY).days + 1


def format_version(day: Optional[_dt.date], n: int) -> str:
    """Render ``MAJOR.DAY.N``. No date, a date before the epoch, or n < 0 => the fallback."""
    if day is None or n < 0 or day_number(day) < 1:
        return FALLBACK_VERSION
    return f"{MAJOR_VERSION}.{day_number(day)}.{n}"


def parse_version(v: Optional[str]) -> Optional[Tuple[int, int, int]]:
    """``"1.179.5"`` -> ``(1, 179, 5)``; anything else (e.g. the old ``"35.85"``) -> ``None``."""
    m = _VERSION_RE.match((v or "").strip())
    return tuple(int(g) for g in m.groups()) if m else None  # type: ignore[return-value]


def effective_days(chain: Sequence[Commit]) -> List[_dt.date]:
    """Per-commit day along an oldest-first chain, as a running maximum."""
    out: List[_dt.date] = []
    best: Optional[_dt.date] = None
    for _sha, ts in chain:
        d = phoenix_day(ts)
        if best is None or d > best:
            best = d
        out.append(best)
    return out


def version_for_chain(chain: Sequence[Commit]) -> str:
    """The version of the LAST commit of an oldest-first first-parent chain."""
    if not chain:
        return FALLBACK_VERSION
    days = effective_days(chain)
    last = days[-1]
    n = sum(1 for d in days if d == last)
    return format_version(last, n)


def chain_is_complete(chain: Sequence[Commit], root_reached: bool) -> bool:
    """True when ``chain`` holds every commit of its last day.

    That is the case when the chain starts at the repository root, or when an
    earlier day is visible before the last day's commits begin.
    """
    if not chain:
        return False
    if root_reached:
        return True
    days = effective_days(chain)
    return days[0] < days[-1]


def versions_along(chain: Sequence[Commit]) -> List[str]:
    """The version every commit of the chain would carry (oldest first)."""
    days = effective_days(chain)
    out: List[str] = []
    count = 0
    prev: Optional[_dt.date] = None
    for d in days:
        count = count + 1 if d == prev else 1
        prev = d
        out.append(format_version(d, count))
    return out


# ── git access ───────────────────────────────────────────────────────────────

def _git(root: Path, *args: str) -> Optional[str]:
    try:
        out = subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                             text=True, timeout=20, check=False)
    except Exception:
        return None
    return out.stdout if out.returncode == 0 else None


def first_parent_chain(root: Path, rev: str = "HEAD") -> Tuple[List[Commit], bool]:
    """Oldest-first first-parent chain ``(sha, epoch)`` reachable from ``rev``.

    The bool says whether the walk reached a real root commit (False on a
    shallow checkout, where history just stops).
    """
    raw = _git(root, "log", "--first-parent", "--reverse", "--format=%H %ct", rev)
    if raw is None:
        return [], False
    chain: List[Commit] = []
    for line in raw.splitlines():
        parts = line.split()
        if len(parts) == 2:
            chain.append((parts[0], int(parts[1])))
    if not chain:
        return [], False
    # On a shallow checkout the oldest commit's parents are hidden; it is a real
    # root only when it is NOT one of the shallow boundary commits (.git/shallow).
    boundary: set = set()
    if (_git(root, "rev-parse", "--is-shallow-repository") or "").strip() == "true":
        sp = (_git(root, "rev-parse", "--git-path", "shallow") or "").strip()
        if sp:
            p = Path(sp) if os.path.isabs(sp) else root / sp
            try:
                boundary = set(p.read_text().split())
            except Exception:
                boundary = {chain[0][0]}  # unreadable: assume truncated
    return chain, chain[0][0] not in boundary


def release_info(root: Path, rev: str = "HEAD") -> Optional[Dict[str, object]]:
    """The release record for ``rev``, or ``None`` when git cannot say.

    Keys: version, build (short SHA), commit (full SHA), committed_at (UTC ISO),
    complete (bool: whether the history was deep enough for N to be exact).
    """
    chain, root_reached = first_parent_chain(root, rev)
    if not chain:
        return None
    sha, ts = chain[-1]
    complete = chain_is_complete(chain, root_reached)
    if complete:
        version = version_for_chain(chain)
    else:
        version = format_version(effective_days(chain)[-1], 0)
    return {
        "version": version,
        "build": sha[:7],
        "commit": sha,
        "committed_at": _dt.datetime.fromtimestamp(ts, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "complete": complete,
    }


# ── the stamp ────────────────────────────────────────────────────────────────

def read_stamp(root: Path = _REPO_ROOT) -> Optional[Dict[str, object]]:
    """The deploy-time stamp if present, well formed, and for THIS checkout's HEAD."""
    try:
        data = json.loads((root / STAMP_RELPATH).read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict) or parse_version(str(data.get("version", ""))) is None:
        return None
    commit = str(data.get("commit", ""))
    head = (_git(root, "rev-parse", "HEAD") or "").strip()
    if head and not (commit and head.startswith(commit[:40]) or commit.startswith(head)):
        return None  # stamped for a different commit than the one checked out
    return data


def write_stamp(path: Path, info: Dict[str, object], built_at: Optional[str] = None) -> None:
    body = {
        "version": info["version"], "build": info["build"], "commit": info["commit"],
        "committed_at": info["committed_at"],
        "built_at": built_at or _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


# ── runtime accessors (cached) ───────────────────────────────────────────────

_cached_version: Optional[str] = None
_cached_build: Optional[str] = None


def _compute_version(root: Path = _REPO_ROOT) -> str:
    override = os.environ.get("ORWELL_FE_VERSION")
    if override:
        return override.strip().lstrip("v") or FALLBACK_VERSION
    stamp = read_stamp(root)
    if stamp:
        return str(stamp["version"])
    info = release_info(root)
    return str(info["version"]) if info else FALLBACK_VERSION


def get_version() -> str:
    """The bare ``MAJOR.DAY.N`` release version (cached)."""
    global _cached_version
    if _cached_version is None:
        _cached_version = _compute_version()
    return _cached_version


def get_display_version() -> str:
    """The version with the conventional ``v`` prefix, e.g. ``v2026.12.02.5``."""
    return f"v{get_version()}"


def _compute_build(root: Path = _REPO_ROOT) -> str:
    override = os.environ.get("ORWELL_FE_BUILD")
    if override:
        return override.strip() or "unknown"
    sha = (_git(root, "rev-parse", "--short", "HEAD") or "").strip()
    if sha:
        return sha
    stamp = read_stamp(root)
    return str(stamp["build"]) if stamp and stamp.get("build") else "unknown"


def get_build() -> str:
    """The deployed checkout's short commit SHA (cached), e.g. ``e0a7eb3``."""
    global _cached_build
    if _cached_build is None:
        _cached_build = _compute_build()
    return _cached_build


# ── command line (used by deploy/orwell-update.sh) ───────────────────────────

def _main(argv: List[str]) -> int:
    """compute <repo> <rev>  -> JSON release record on stdout; exit 2 if the history is too shallow.
    live <repo>              -> the live stamp's version on stdout (empty when none).
    write <repo> <rev> <out> -> compute and write the stamp file (exit 2 if too shallow).
    cmp <a> <b>              -> prints -1/0/1; exit 3 when either is not a MAJOR.DAY.N version."""
    if len(argv) >= 3 and argv[0] in ("compute", "write"):
        info = release_info(Path(argv[1]), argv[2])
        if info is None:
            print("no git history", file=sys.stderr)
            return 1
        if argv[0] == "write" and info["complete"]:
            write_stamp(Path(argv[3]), info)
        print(json.dumps(info))
        return 0 if info["complete"] else 2
    if len(argv) >= 2 and argv[0] == "live":
        try:
            data = json.loads((Path(argv[1]) / STAMP_RELPATH).read_text(encoding="utf-8"))
            v = str(data.get("version", ""))
            print(f"{v} {data.get('commit', '')}" if parse_version(v) else "")
        except Exception:
            print("")
        return 0
    if len(argv) == 3 and argv[0] == "cmp":
        a, b = parse_version(argv[1]), parse_version(argv[2])
        if a is None or b is None:
            return 3
        print((a > b) - (a < b))
        return 0
    print(_main.__doc__, file=sys.stderr)
    return 64


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))

"""Front-end release version: day-numbered scheme ``MAJOR.DAY.N`` (decision record 0026).

Replaces the PR-number scheme, which went backwards because PRs merge out of
order. These tests pin: the formatter, the day boundary in America/Phoenix, the
shallow / no-history / stamp paths, and the strictly-increasing property over the
real first-parent history of main (a committed 1,000-commit capture, plus the
live checkout's own history when it is deep enough).
"""

import datetime as dt
import importlib
import json
import os
import subprocess
from pathlib import Path

import pytest


ver = importlib.import_module("src.orwell_version")

FIXTURE = Path(__file__).parent / "fixtures" / "main_first_parent_1000.txt"
REPO_ROOT = Path(ver.__file__).resolve().parent.parent.parent
HOUR = 3600


def _utc(y, mo, d, h=0, mi=0):
    return int(dt.datetime(y, mo, d, h, mi, tzinfo=dt.timezone.utc).timestamp())


def _fixture_chain():
    out = []
    for line in FIXTURE.read_text().splitlines():
        sha, ts = line.split()
        out.append((sha, int(ts)))
    return out


# ── formatter ────────────────────────────────────────────────────────────────

def test_format_is_major_day_n_and_reads_like_an_ordinary_version():
    assert ver.format_version(dt.date(2026, 12, 2), 5) == "1.179.5"
    assert ver.format_version(dt.date(2026, 6, 7), 1) == "1.1.1"   # the first day is day 1
    assert ver.format_version(dt.date(2026, 12, 3), 12) == "1.180.12"


def test_day_number_epoch_and_today():
    assert ver.EPOCH_DAY == dt.date(2026, 6, 7)
    assert ver.day_number(dt.date(2026, 6, 7)) == 1
    assert ver.day_number(dt.date(2026, 12, 2)) == 179


def test_major_bump_keeps_the_version_rising(monkeypatch):
    before = ver.parse_version(ver.format_version(dt.date(2026, 12, 2), 9))
    monkeypatch.setattr(ver, "MAJOR_VERSION", 2)
    after = ver.parse_version(ver.format_version(dt.date(2026, 12, 3), 1))
    assert after > before


def test_format_none_or_negative_falls_back():
    assert ver.format_version(None, 3) == ver.FALLBACK_VERSION
    assert ver.format_version(dt.date(2026, 6, 8), -1) == ver.FALLBACK_VERSION
    assert ver.format_version(dt.date(2026, 6, 6), 1) == ver.FALLBACK_VERSION  # before the epoch
    assert ver.FALLBACK_VERSION == "0.0.0"


def test_parse_version_round_trip_and_rejects_old_shape():
    assert ver.parse_version("1.179.5") == (1, 179, 5)
    assert ver.parse_version("36.93") is None  # the old PR-number shape
    assert ver.parse_version("2026.12.02.5") is None  # the interim calendar shape
    assert ver.parse_version("") is None and ver.parse_version(None) is None


# ── the day is the America/Phoenix day (UTC-7, no DST) ───────────────────────

def test_phoenix_day_boundary():
    # 06:59 UTC is still the previous Phoenix day; 07:00 UTC starts the new one.
    assert ver.phoenix_day(_utc(2026, 12, 2, 6, 59)) == dt.date(2026, 12, 1)
    assert ver.phoenix_day(_utc(2026, 12, 2, 7, 0)) == dt.date(2026, 12, 2)
    # No DST: the same offset in July.
    assert ver.phoenix_day(_utc(2026, 7, 2, 6, 59)) == dt.date(2026, 7, 1)


# ── counter and monotonicity (pure) ──────────────────────────────────────────

def test_counter_counts_first_parent_commits_of_the_day():
    chain = [("a", _utc(2026, 12, 1, 20)), ("b", _utc(2026, 12, 2, 8)),
             ("c", _utc(2026, 12, 2, 9)), ("d", _utc(2026, 12, 2, 10))]
    assert ver.versions_along(chain) == ["1.178.1", "1.179.1", "1.179.2", "1.179.3"]
    assert ver.version_for_chain(chain) == "1.179.3"


def test_a_commit_with_a_slow_clock_cannot_go_backwards():
    chain = [("a", _utc(2026, 12, 3, 12)), ("b", _utc(2026, 12, 2, 12)), ("c", _utc(2026, 12, 3, 13))]
    vs = ver.versions_along(chain)
    assert vs == ["1.180.1", "1.180.2", "1.180.3"]
    assert [ver.parse_version(v) for v in vs] == sorted(ver.parse_version(v) for v in vs)


def test_empty_chain_is_the_fallback():
    assert ver.version_for_chain([]) == ver.FALLBACK_VERSION


def test_chain_completeness_rules():
    one_day = [("a", _utc(2026, 12, 2, 8)), ("b", _utc(2026, 12, 2, 9))]
    assert not ver.chain_is_complete(one_day, root_reached=False)   # shallow: N unknown
    assert ver.chain_is_complete(one_day, root_reached=True)        # real root
    two_days = [("z", _utc(2026, 12, 1, 8))] + one_day
    assert ver.chain_is_complete(two_days, root_reached=False)      # an earlier day is visible
    assert not ver.chain_is_complete([], root_reached=True)


# ── the property over real history ───────────────────────────────────────────

def _assert_strictly_increasing(chain):
    parsed = [ver.parse_version(v) for v in ver.versions_along(chain)]
    assert None not in parsed
    for prev, cur in zip(parsed, parsed[1:]):
        assert cur > prev, f"version went backwards or repeated: {prev} -> {cur}"


def test_real_main_history_fixture_is_strictly_increasing():
    chain = _fixture_chain()
    assert len(chain) >= 1000
    _assert_strictly_increasing(chain)


def test_window_computation_matches_full_computation_on_real_history():
    # What deploy computes from a fetched window must equal what the full history says,
    # for the last commit of every window that shows an earlier day first.
    chain = _fixture_chain()
    for end in (len(chain), len(chain) - 7, len(chain) - 120, len(chain) - 400):
        full = ver.version_for_chain(chain[:end])
        # Window: back to the commit just before the last day starts.
        days = ver.effective_days(chain[:end])
        start = max(i for i, d in enumerate(days) if d < days[-1])
        assert ver.version_for_chain(chain[start:end]) == full


def test_live_checkout_history_is_strictly_increasing():
    # Last 1,000 first-parent commits of THIS checkout (fewer where CI's checkout is shallow;
    # the committed capture above always covers the full 1,000).
    if subprocess.run(["git", "-C", str(REPO_ROOT), "rev-parse", "--verify", "-q", "HEAD"], capture_output=True).returncode != 0:
        pytest.skip("this copy has no commits (the test runners sync the files without .git)")
    chain, _root = ver.first_parent_chain(REPO_ROOT, "HEAD")
    assert chain
    _assert_strictly_increasing(chain[-1000:])


# ── git-backed paths on throwaway repos ──────────────────────────────────────

def _git(cwd, *args, env=None):
    e = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
             GIT_COMMITTER_EMAIL="t@t")
    e.update(env or {})
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True, env=e)


def _make_repo(path, stamps):
    path.mkdir()
    _git(path, "init", "-q", "-b", "main")
    for i, ts in enumerate(stamps):
        d = f"{ts} +0000"
        _git(path, "commit", "-q", "--allow-empty", "-m", f"c{i} (#{100 - i})",
             env={"GIT_AUTHOR_DATE": d, "GIT_COMMITTER_DATE": d})
    return path


STAMPS = [_utc(2026, 12, 1, 20), _utc(2026, 12, 2, 8), _utc(2026, 12, 2, 9), _utc(2026, 12, 2, 10)]


def test_full_history_release_info(tmp_path):
    repo = _make_repo(tmp_path / "r", STAMPS)
    info = ver.release_info(repo)
    assert info["version"] == "1.179.3" and info["complete"] is True
    assert info["build"] == info["commit"][:7]
    assert ver.release_info(repo, "HEAD~1")["version"] == "1.179.2"


def test_shallow_checkout_is_incomplete_and_reports_n_zero(tmp_path):
    src = _make_repo(tmp_path / "src", STAMPS)
    shallow = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{src}", str(shallow)], check=True)
    info = ver.release_info(shallow)
    assert info["complete"] is False
    assert info["version"] == "1.179.0"
    # One day of window is not enough to be sure; two commits of the same day still incomplete,
    # but once an earlier day is in the window the count is exact.
    subprocess.run(["git", "-C", str(shallow), "fetch", "-q", "--depth", "4"], check=True)
    deep = ver.release_info(shallow)
    assert deep["complete"] is True and deep["version"] == "1.179.3"


def test_no_git_is_the_fallback(tmp_path, monkeypatch):
    monkeypatch.delenv("ORWELL_FE_VERSION", raising=False)
    assert ver.release_info(tmp_path) is None
    assert ver._compute_version(tmp_path) == ver.FALLBACK_VERSION
    monkeypatch.setenv("PATH", "")  # git not on PATH either
    assert ver._compute_version(tmp_path) == ver.FALLBACK_VERSION


# ── the stamp ────────────────────────────────────────────────────────────────

def test_stamp_is_used_when_it_matches_head_and_ignored_otherwise(tmp_path, monkeypatch):
    monkeypatch.delenv("ORWELL_FE_VERSION", raising=False)
    repo = _make_repo(tmp_path / "r", STAMPS)
    info = ver.release_info(repo)
    (repo / "frontend").mkdir()
    ver.write_stamp(repo / ver.STAMP_RELPATH, {**info, "version": "1.179.77"})
    assert ver._compute_version(repo) == "1.179.77"
    # A new commit moves HEAD: the stamp no longer describes this checkout.
    _git(repo, "commit", "-q", "--allow-empty", "-m", "next")
    assert ver.read_stamp(repo) is None
    assert ver._compute_version(repo) != "1.179.77"


def test_malformed_stamp_is_ignored(tmp_path):
    repo = _make_repo(tmp_path / "r", STAMPS)
    (repo / "frontend").mkdir()
    (repo / ver.STAMP_RELPATH).write_text(json.dumps({"version": "36.93", "commit": "x"}))
    assert ver.read_stamp(repo) is None
    (repo / ver.STAMP_RELPATH).write_text("not json")
    assert ver.read_stamp(repo) is None


def test_cli_compute_write_and_cmp(tmp_path):
    repo = _make_repo(tmp_path / "r", STAMPS)
    (repo / "frontend").mkdir()
    script = str(Path(ver.__file__))
    out = subprocess.run(["python3", script, "write", str(repo), "HEAD", str(repo / ver.STAMP_RELPATH)],
                         capture_output=True, text=True)
    assert out.returncode == 0 and json.loads(out.stdout)["version"] == "1.179.3"
    stamp = json.loads((repo / ver.STAMP_RELPATH).read_text())
    assert stamp["version"] == "1.179.3" and stamp["built_at"].endswith("Z")
    live = subprocess.run(["python3", script, "live", str(repo)], capture_output=True, text=True)
    assert live.stdout.split()[0] == "1.179.3"
    cmp = lambda a, b: subprocess.run(["python3", script, "cmp", a, b], capture_output=True, text=True)
    assert cmp("1.179.3", "1.179.10").stdout.strip() == "-1"   # numeric, not lexical
    assert cmp("1.180.1", "1.179.9").stdout.strip() == "1"
    assert cmp("1.179.3", "1.179.3").stdout.strip() == "0"
    assert cmp("36.93", "1.179.3").returncode == 3


def test_cli_shallow_exits_2_and_writes_nothing(tmp_path):
    src = _make_repo(tmp_path / "src", STAMPS)
    shallow = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{src}", str(shallow)], check=True)
    (shallow / "frontend").mkdir()
    out = subprocess.run(["python3", str(Path(ver.__file__)), "write", str(shallow), "HEAD",
                          str(shallow / ver.STAMP_RELPATH)], capture_output=True, text=True)
    assert out.returncode == 2
    assert not (shallow / ver.STAMP_RELPATH).exists()


# ── cached accessors ─────────────────────────────────────────────────────────

def test_get_version_is_calendar_shaped_and_display_has_v(monkeypatch):
    monkeypatch.delenv("ORWELL_FE_VERSION", raising=False)
    monkeypatch.setattr(ver, "_cached_version", None)
    v = ver.get_version()
    assert ver.parse_version(v) is not None or v == ver.FALLBACK_VERSION
    assert ver.get_display_version() == "v" + v
    assert ver.get_version() is ver.get_version()  # cached


def test_override_env_wins(monkeypatch):
    monkeypatch.setenv("ORWELL_FE_VERSION", "v2.5.9")
    assert ver._compute_version() == "2.5.9"
    monkeypatch.setenv("ORWELL_FE_VERSION", "7.07")
    assert ver._compute_version() == "7.07"


# ── one version source for every display (Kevin 2026-12-02) ──────────────────

FRONTEND = Path(__file__).resolve().parent.parent


def _src(rel):
    return (FRONTEND / rel).read_text(encoding="utf-8")


def test_every_python_version_comes_from_the_release_version():
    import re
    # No hard-coded semver left in the constants modules or the FastAPI app.
    for rel in ("core/constants.py", "src/constants.py"):
        text = _src(rel)
        assert not re.search(r'APP_VERSION\s*=\s*["\']', text), f"{rel} hard-codes a version"
        assert "orwell_version" in text, f"{rel} must take APP_VERSION from src.orwell_version"
    app = _src("app.py")
    assert not re.search(r'FastAPI\([^)]*version\s*=\s*["\']', app, re.S), "FastAPI(version=...) is hard-coded"
    assert "version=_release_version()" in app
    health = _src("routes/admin_health_routes.py")
    assert "from core.constants import APP_VERSION" not in health
    assert 'out["frontendApp"] = get_version()' in health and "get_display_version()" in health


def test_app_version_constants_are_the_release_version():
    import core.constants as cc
    import src.constants as sc
    assert cc.APP_VERSION == sc.APP_VERSION
    assert ver.parse_version(cc.APP_VERSION) is not None or cc.APP_VERSION == ver.FALLBACK_VERSION


def test_every_browser_version_display_reads_api_version():
    import re
    # login screen, settings footer and the index shell all fetch /api/version; the session label
    # reads the value the shell stored. Nothing else may render a version of its own.
    assert "/api/version" in _src("static/login.html")
    assert "/api/version" in _src("static/js/settings.js")
    index = _src("static/index.html")
    assert re.search(r"fetch\('/api/version'\)[^;]*window\._appVersion\s*=\s*d\.version", index, re.S)
    assert "window._appVersion" in _src("static/app.js")
    # A literal "v1.2.3"-style version string in a display file means a second source.
    for rel in ("static/login.html", "static/js/settings.js", "static/app.js"):
        text = _src(rel)
        for m in re.finditer(r"""['"`]v\d+\.\d+(\.\d+)?['"`]""", text):
            raise AssertionError(f"{rel}: hard-coded version string {m.group(0)}")
    # Any file that touches _appVersion must be one of the known displays.
    users = {p.relative_to(FRONTEND).as_posix() for p in (FRONTEND / "static").rglob("*")
             if p.suffix in (".js", ".html") and "vendor" not in p.parts and "node_modules" not in p.parts
             and "window._appVersion" in p.read_text(encoding="utf-8", errors="ignore")}
    assert users <= {"static/app.js", "static/index.html", "static/js/settings.js"}, users

"""ORW-1746 - every scripts/ folder that holds pytest files (test_*.py) must be RUN by CI, and a change in it must trigger the job that runs it.

Root cause: the harness tests beside the live-run and rehearsal-kit scripts ran in no CI job. A change under those folders did run fe-unit (FE_READS_REPO_RE in ci/path-lanes.sh, because
front-end tests read some of the scripts), but fe-unit ran only frontend/tests, so harness edits merged with no CI proof, and one rehearsal-kit drift test had already gone red unseen.
fe-unit now runs those folders in a separate pytest step. This test keeps both halves honest for any scripts/ folder that gains a test file: the frontend lane filter matches it, and the
fe-unit job runs it in an invocation that does not also collect frontend/tests (their basenames would collide in one rootdir). Its siblings: test_ci_fe_reads_repo_filter.py and
test_ci_fe_reads_engine_filter.py (the filter half for files the front-end tests READ).
"""
import re
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
LANES = (REPO / "ci" / "path-lanes.sh").read_text(encoding="utf-8")
CI = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")


def _test_dirs() -> list[str]:
    """Every folder under scripts/ that holds a test_*.py file, as a repo-relative path."""
    return sorted({p.parent.relative_to(REPO).as_posix() for p in (REPO / "scripts").rglob("test_*.py") if "__pycache__" not in p.parts})


def _frontend_filter() -> "re.Pattern[str]":
    parts = []
    for name in ("FRONTEND_RE", "FE_READS_ENGINE_RE", "FE_READS_REPO_RE"):
        m = re.search(name + r"='([^']+)'", LANES)
        assert m, f"{name} is gone from ci/path-lanes.sh"
        parts.append(m.group(1))
    assert re.search(r'frontend\)\s+re="\$FRONTEND_RE\|\$FE_READS_ENGINE_RE\|\$FE_READS_REPO_RE"', LANES), "the frontend lane no longer ORs the three filters"
    return re.compile("|".join(f"(?:{p})" for p in parts))


def _job(name: str) -> str:
    m = re.search(rf"(?m)^  {re.escape(name)}:\n(.*?)(?=^  [A-Za-z0-9_-]+:\n|\Z)", CI, re.S)
    assert m, f"job {name} is gone from ci.yml"
    return m.group(1)


def _pytest_runs(job: str) -> list[str]:
    return [line for line in re.findall(r"(?m)^\s*run: (.*)$", job) if "pytest" in line]


def test_the_scan_finds_the_harness_test_folders():
    dirs = _test_dirs()
    assert "scripts/live-run" in dirs and "scripts/rehearsal-kit" in dirs, f"scan found {dirs}: the scripts/ test-folder scan is broken"


def test_a_change_in_every_scripts_test_folder_runs_the_frontend_lane():
    flt = _frontend_filter()
    for d in _test_dirs():
        for f in sorted((REPO / d).glob("test_*.py")):
            rel = f.relative_to(REPO).as_posix()
            assert flt.search(rel), f"{rel} changes would not run fe-unit: add {d}/ to FE_READS_REPO_RE in ci/path-lanes.sh"


def test_fe_unit_runs_every_scripts_test_folder_apart_from_frontend_tests():
    runs = _pytest_runs(_job("fe-unit"))
    for d in _test_dirs():
        hits = [r for r in runs if re.search(rf"(?:^|\s)(?:\.\./)?{re.escape(d)}/?(?:\s|$)", r)]
        assert hits, f"no fe-unit pytest step runs {d}: its test_*.py files would merge with no CI proof (ORW-1746)"
        for r in hits:
            assert not re.search(r"(?:^|\s)tests/?(?:\s|$)", r), f"{d} is collected in the same pytest run as frontend/tests: duplicate test basenames break one rootdir ({r})"


def test_the_scripts_test_folders_run_together_have_no_duplicate_basenames():
    """They share one pytest invocation (no __init__.py, rootdir-relative import): two test files with one basename would fail collection."""
    names = Counter(p.name for d in _test_dirs() for p in (REPO / d).glob("test_*.py"))
    dupes = sorted(n for n, c in names.items() if c > 1)
    assert not dupes, f"duplicate test basenames across scripts/ test folders: {dupes} - rename one or run the folders in separate invocations"


# ORW-1749: the same rule for test folders inside frontend/ but outside frontend/tests (pyproject testpaths is "tests" only, so the main fe-unit run never collects them).
# frontend/gateway/tests (the 0072 gateway's Vault-wall tests) ran nowhere and had gone red unseen.
_FE = REPO / "frontend"
_FE_SKIP = {".venv", "venv", "node_modules", "__pycache__", "tests"}


def _frontend_extra_test_dirs() -> list[str]:
    """Every folder under frontend/ (not frontend/tests, not a virtualenv) that holds a test_*.py file, relative to frontend/."""
    out = set()
    for p in _FE.rglob("test_*.py"):
        rel = p.relative_to(_FE)
        if rel.parts[0] in _FE_SKIP or any(part in (".venv", "venv", "node_modules", "__pycache__") for part in rel.parts):
            continue
        out.add(rel.parent.as_posix())
    return sorted(out)


def test_the_scan_finds_the_gateway_test_folder():
    dirs = _frontend_extra_test_dirs()
    assert "gateway/tests" in dirs, f"scan found {dirs}: the frontend/ extra test-folder scan is broken"


def test_a_change_in_every_frontend_extra_test_folder_runs_the_frontend_lane():
    flt = _frontend_filter()
    for d in _frontend_extra_test_dirs():
        for f in sorted((_FE / d).glob("test_*.py")):
            rel = f.relative_to(REPO).as_posix()
            assert flt.search(rel), f"{rel} changes would not run fe-unit (ci/path-lanes.sh)"


def test_fe_unit_runs_every_frontend_extra_test_folder_apart_from_frontend_tests():
    runs = [r for r in _pytest_runs(_job("fe-unit")) if r.startswith("cd frontend &&")]
    for d in _frontend_extra_test_dirs():
        hits = [r for r in runs if re.search(rf"(?:^|\s){re.escape(d)}/?(?:\s|$)", r)]
        assert hits, f"no fe-unit pytest step (run from frontend/) runs {d}: its test_*.py files would merge with no CI proof (ORW-1749)"
        for r in hits:
            assert not re.search(r"(?:^|\s)tests/?(?:\s|$)", r), f"frontend/{d} is collected in the same pytest run as frontend/tests: duplicate test basenames break one rootdir ({r})"

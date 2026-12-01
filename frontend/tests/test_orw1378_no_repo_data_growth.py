"""ORW-1378: a test run must never write the LLM I/O archive (or any other data-dir file) into the repo's frontend/data.

Every turn-producing test went through `llm_trace.record_llm_call`, which appends to `<frontend>/data/llm-io.jsonl` unless `DATA_DIR` is set; runs left
0.4-1.5 GB each in the worktree and filled the build server's /data volume. conftest now points `DATA_DIR` at a per-process temp dir. Roles only."""
import os

from src import llm_trace

REPO_DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
MAX_GROWTH = 1024 * 1024


def _sizes() -> dict:
    out = {}
    for root, _dirs, files in os.walk(REPO_DATA):
        for n in files:
            p = os.path.join(root, n)
            try:
                out[p] = os.path.getsize(p)
            except OSError:
                pass
    return out


def test_turn_does_not_touch_repo_llm_io_archive():
    before = _sizes()
    for _ in range(3):
        llm_trace.record_llm_call(kind="chat", model="m", messages=[{"role": "user", "content": "x" * 2000}],
                                  response={"text": "y" * 2000}, ok=True, duration_ms=1)
    after = _sizes()
    repo_archive = os.path.join(REPO_DATA, "llm-io.jsonl")
    assert after.get(repo_archive) == before.get(repo_archive), "a test wrote the repo's frontend/data/llm-io.jsonl"
    assert not os.path.exists(repo_archive) or repo_archive in before
    grown = {p: s - before.get(p, 0) for p, s in after.items() if s - before.get(p, 0) > MAX_GROWTH}
    assert not grown, f"files under frontend/data grew by more than 1 MB: {grown}"
    assert os.path.realpath(llm_trace.trace_path()) != os.path.realpath(repo_archive)

"""ORW-1717: the live nightly cannot pass without ever reaching the narrator. Counts only; no key, endpoint row or message text is read."""
import importlib.util
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("_live_honesty", ROOT / "frontend" / "scripts" / "_live_honesty.py")
lh = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lh)

REFUSED = "ERROR [text-routing] refused a text call to OpenRouter (model 'm'): no keyed direct DeepSeek endpoint\n"
ROUND = "INFO [agent-debug] round=1 model=m tools_sent=3\n"


def _log(tmp_path, refused=0, rounds=0):
    (tmp_path / "fe.log").write_text(REFUSED * refused + ROUND * rounds, encoding="utf-8")
    return str(tmp_path)


def test_every_call_refused_and_no_prose_is_invalid(tmp_path):
    out = _log(tmp_path, refused=531)
    assert lh.finish(0, out) == lh.EXIT_INVALID  # the leg's own checks said pass
    why = json.loads((tmp_path / "honesty.json").read_text())
    assert why["ok"] is False and why["refused"] == 531 and why["rounds"] == 0 and "0 prose rounds" in why["why"]


def test_a_clean_run_keeps_its_own_exit_code(tmp_path):
    out = _log(tmp_path, rounds=12)
    assert lh.finish(0, out) == 0
    assert lh.finish(1, out) == 1  # an ordinary regression stays the leg's own warning


def test_a_small_share_of_refusals_passes_and_a_large_one_does_not(tmp_path):
    assert lh.verdict(1, 40)[0] is True
    assert lh.verdict(10, 40)[0] is False
    assert lh.verdict(0, 0)[0] is True  # nothing refused: a missing key fails in the leg itself, not here


def test_no_log_is_not_a_refusal(tmp_path):
    assert lh.finish(1, str(tmp_path)) == 1


def test_every_live_leg_is_wrapped_and_the_workflow_fails_an_invalid_run():
    for name in ("two_window", "dr_wall", "overseer_active", "coalesce"):
        src = (ROOT / "frontend" / "scripts" / f"_verify_{name}_live.py").read_text()
        assert "_live_honesty.finish(main(), OUT)" in src, name
    wf = (ROOT / ".github" / "workflows" / "live-harness-nightly.yml").read_text()
    assert wf.count('"$rc" -eq 3') == 4
    assert "fail the run when a leg never reached the narrator" in wf and "live-invalid" in wf

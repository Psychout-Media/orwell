"""ORW-1498: the real-host denylist must not drop a sentence that names a houseguest whose surname is also the real host's. "Chen" is a common surname the cast generator deals; the host is caught
by the full name or by the surname right after a host cue, in Python and in JS (parity). Roles and invented names only."""
import importlib

import pytest

deny = importlib.import_module("test_1784_real_world_denylist")

KEPT = [
    "Marcus Chen laughs at the table.",
    "Chen glances at the HOH and says nothing.",
    "The HOH hosted the dinner, and Chen carried the plates.",
    "She tells Chen to meet her by the kitchen.",
    "Chen and the veto winner talk strategy.",
]
DROPPED = [
    "Julie Chen welcomes you.",
    "julie chen welcomes you.",
    "The host, Chen, announces.",
    "The host Chen announces.",
    "The host is Chen.",
    "Grodner built the show.",
]
TAIL = " The lights dim."


@pytest.mark.timeout(30)
@pytest.mark.parametrize("line", KEPT)
def test_py_a_houseguest_with_the_same_surname_keeps_the_sentence(line):
    assert deny._scrub_game_leak(line + TAIL).strip() == (line + TAIL).strip()


@pytest.mark.timeout(30)
@pytest.mark.parametrize("line", DROPPED)
def test_py_the_real_host_is_still_caught(line):
    assert deny._scrub_game_leak(line + TAIL).strip() == TAIL.strip()


@pytest.mark.skipif(deny._NODE is None, reason="node not available")
def test_js_has_the_same_verdicts_as_python():
    cases = [[l + TAIL, (l + TAIL)] for l in KEPT] + [[l + TAIL, TAIL.strip()] for l in DROPPED]
    res = deny._run_js_scrub(cases)
    assert "OK" in res.stdout, f"stdout={res.stdout!r} stderr={res.stderr!r}"

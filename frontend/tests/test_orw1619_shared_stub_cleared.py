"""ORW-1619: the scripted-narrator stub (`STUB` in test_m0_3_midgen_join) is one module-global object shared by every test module that imports it (about forty), and the browser
lane runs several modules in one xdist worker. The per-test clear (ORW-1392's `_fresh_stub_script`) was autouse only inside test_m0_3_midgen_join, so in every other module an entry a
test queued and never used (a failed, skipped or partly run test) was taken by the next test's turn on that worker: a gated reply held a later casting turn open, or a held reply was
answered early. The clear now lives in the shared conftest and runs before every test. Run in its own pytest session so the two probe tests are in order on one process. Non-browser."""
import os
import subprocess
import sys

from _ci_shard import nested_env

HERE = os.path.dirname(os.path.abspath(__file__))


def test_a_stub_entry_left_by_one_test_never_reaches_the_next_in_another_module():
    r = subprocess.run([sys.executable, "-m", "pytest", os.path.join(HERE, "_orw1619_stub_probe.py"), "-q", "-p", "no:cacheprovider", "-p", "no:xdist", "-p", "no:randomly"],
                       cwd=os.path.dirname(HERE), env=nested_env(os.environ), capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-2000:]
    assert "2 passed" in r.stdout, r.stdout[-2000:]

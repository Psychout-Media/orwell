"""ORW-1619 probe (run by test_orw1619_shared_stub_cleared.py in its own pytest session, never collected by the suite): a module OTHER than test_m0_3_midgen_join that uses the
shared scripted-narrator stub. The first test leaves every queue and the toast reader set, the way a failed, skipped or partly run test does; the second must start clean."""
from test_m0_3_midgen_join import STUB


def test_1_leaves_the_stub_dirty():
    STUB.script.append({"deltas": ["left behind"], "delay": 0})
    STUB.reading_script.append({"proposals": []})
    STUB.forced_script.append({"tool_calls": []})
    STUB.toast_reader = lambda _msg: []


def test_2_starts_with_a_clean_stub():
    assert STUB.script == [], "a scripted reply left by an earlier test is still queued"
    assert STUB.reading_script == [] and STUB.forced_script == []
    assert STUB.toast_reader is None

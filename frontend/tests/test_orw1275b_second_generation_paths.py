"""ORW-1275 (TC-0.16) follow-up: every corrective path that makes the narrator write the reply a second time counts toward the redo rate
(a `reply-redo:*` counter, matched by the report's `reply-redo` prefix). Roles only; no live model."""
import importlib
import inspect
import re

al = importlib.import_module("src.agent_loop")
report = importlib.import_module("src.orwell_accuracy_report")

SRC = inspect.getsource(al)
KINDS = ("question-cut", "scene-cut", "opener-refire", "narrate-nudge")


def test_each_second_generation_site_counts_itself_where_it_spends_its_reprompt():
    for k in KINDS:
        # the counter sits in the same block as the re-prompt it counts (either just before, with the flag set first, or right after)
        near = re.search(r'_note_counter\(owner, "reply-redo:%s"\)' % re.escape(k), SRC)
        assert near, k
        window = SRC[max(0, near.start() - 400):near.start()]
        assert "_guardrail_reprompts += 1" in window, k


def test_the_report_counts_them_in_the_redo_rate_and_a_turn_counts_once():
    rows = [{"counters": {"reply-redo:scene-cut": 1, "reply-redo:question-cut": 1}}, {"counters": {}}, {"counters": {"reply-redo:opener-refire": 1}}, {"counters": {}}]
    r = report.report_from_rows(rows)
    assert r["redoTurns"] == 2 and r["redoRate"] == 0.5

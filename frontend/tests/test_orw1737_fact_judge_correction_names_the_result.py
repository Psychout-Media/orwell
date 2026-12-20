"""ORW-1737: a fact-judge finding about a result the engine has not announced names WHICH result, so the rewrite has something to act on (it was the generic "leave it out")."""
from src import one_check as oc


def test_an_unannounced_result_is_named_in_the_correction():
    c = oc.build_correction("outcome", {}, 1, key="nominees")
    assert "nominees" in c.lower() and "has not been announced" in c and "does not support" not in c


def test_each_judged_result_has_its_own_words():
    seen = {oc.build_correction("outcome", {}, 1, key=k) for k in ("hoh", "nominees", "veto_decision", "evicted", "competition_result")}
    assert len(seen) == 5


def test_no_key_keeps_the_generic_line():
    assert oc.build_correction("outcome", {}, 1) == "this sentence states a result that has not been announced; leave it out."


def test_an_announced_fact_still_wins_over_the_name():
    c = oc.build_correction("outcome", {"hoh": ["Someone"]}, 1, key="hoh")
    assert "Someone" in c and "not been announced" not in c

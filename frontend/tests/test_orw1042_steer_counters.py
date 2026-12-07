"""ORW-1042: every steer / re-ground directive is counted and logged where it is produced.

A directive that changes the next narration and leaves no counter is invisible (the 11-26 audit found about 25 such). The builders are wrapped by
``orwell_sync_ledger.counted_steer``; this test fails when a function named ``*_steer`` or ``*reground*`` in the two modules that hold them is neither
wrapped nor listed as an exempt helper, so a new one cannot ship uncounted.
"""
import ast
import os
import re

from src import orwell_sync_ledger as led

FE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODULES = ["routes/chat_helpers.py", "src/agent_loop.py"]
# Queue plumbing, not directive producers: the queue counts each new directive in `_reground_enqueue` ("reground-enqueue").
EXEMPT = {"_counted_steer", "_reground_segments", "_reground_enqueue", "_reground_remove", "_reground_withheld_on", "reground_dropped_count"}
NAME = re.compile(r"(_steer$|reground)")


def _unwrapped():
    out = []
    for rel in MODULES:
        tree = ast.parse(open(os.path.join(FE, rel), encoding="utf-8").read())
        for n in tree.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and NAME.search(n.name) and n.name not in EXEMPT:
                decos = {getattr(d, "id", getattr(getattr(d, "func", None), "id", "")) for d in n.decorator_list}
                if "_counted_steer" not in decos:
                    out.append(f"{rel}:{n.lineno} {n.name}")
    return out


def test_every_steer_and_reground_builder_is_counted():
    assert not _unwrapped(), "wrap these with @_counted_steer (or add a queue helper to EXEMPT): " + ", ".join(_unwrapped())


def test_a_wrapped_steer_counts_when_it_produces_something_and_stays_silent_when_it_does_not():
    @led.counted_steer
    def _x_steer(text):
        return text

    before = led.get_steer_counts().get("_x_steer", 0)
    assert _x_steer("") == ""
    assert led.get_steer_counts().get("_x_steer", 0) == before
    assert _x_steer("a note") == "a note"
    assert led.get_steer_counts()["_x_steer"] == before + 1


def test_a_stash_function_that_returns_nothing_counts_every_call():
    @led.counted_steer(always=True)
    def _x_stash_reground(user):
        return None

    before = led.get_steer_counts().get("_x_stash_reground", 0)
    _x_stash_reground("u"); _x_stash_reground("u")
    assert led.get_steer_counts()["_x_stash_reground"] == before + 2


def test_the_queue_counts_a_new_directive_once_and_a_repeat_not_at_all():
    from routes import chat_helpers as ch
    key = "orw1042-key"
    ch._DESYNC_REGROUND.pop(key, None)
    before = led.get_steer_counts().get("reground-enqueue", 0)
    assert ch._reground_enqueue(key, "RE-GROUND ON A THING: one") is True
    assert ch._reground_enqueue(key, "RE-GROUND ON A THING: one") is True
    assert ch._reground_enqueue(key, "RE-GROUND ON A THING: two") is True
    assert led.get_steer_counts()["reground-enqueue"] == before + 2
    ch._DESYNC_REGROUND.pop(key, None)


def test_the_agent_loop_builders_count_through_the_same_wrapper():
    from src import agent_loop as al
    before = led.get_steer_counts().get("_ceremony_narration_steer", 0)
    out = al._ceremony_narration_steer("nominations", "x")
    after = led.get_steer_counts().get("_ceremony_narration_steer", 0)
    assert after == before + (1 if out else 0)
    assert hasattr(al._ceremony_narration_steer, "__wrapped__"), "the builder is wrapped"

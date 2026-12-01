"""ORW-1204: the server's stage-event schema (src/stage_events.py) and its two transports (cast-progress, chat_stream)."""
import inspect
import re

import pytest

from routes import chat_routes, orwell_routes
from src import stage_events as se


def test_event_has_a_small_stable_shape():
    ev = se.stage_event("cast", "authoring", n=9, of=15)
    assert ev == {"type": "stage", "v": 1, "job": "cast", "stage": "authoring", "state": "running",
                  "label": "Building your cast", "n": 9, "of": 15}


def test_turn_and_recap_stages_have_plain_labels():
    assert se.stage_event("turn", "thinking")["label"] == "The house is reacting"
    assert se.stage_event("recap", "writing")["label"] == "Writing the recap"


@pytest.mark.parametrize("bad", [
    dict(job="nope", stage="x"), dict(job="turn", stage=""), dict(job="turn", stage="x", state="weird"),
    dict(job="cast", stage="authoring", n=3), dict(job="cast", stage="authoring", n=16, of=15), dict(job="cast", stage="authoring", n=1, of=0),
])
def test_bad_events_fail_loudly(bad):
    with pytest.raises(ValueError):
        se.stage_event(**bad)


def test_error_event_carries_plain_text():
    assert se.stage_event("turn", "thinking", state="error")["message"] == "Something went wrong."
    assert se.stage_event("turn", "thinking", state="error", message="The narrator timed out.")["message"] == "The narrator timed out."


def test_cast_progress_maps_to_building_your_cast_n_of_15():
    ev = se.cast_stage({"phase": "authoring", "authored": 9, "total": 15, "faces": 0})
    assert (ev["label"], ev["n"], ev["of"], ev["state"]) == ("Building your cast", 9, 15, "running")
    assert se.cast_stage({"phase": "faces", "faces": 4, "total": 15})["label"] == "Taking screen-test photos"
    assert se.cast_stage({"phase": "retrying", "total": 15})["stage"] == "retrying"
    assert se.cast_stage({"phase": "ready", "total": 15})["state"] == "done"
    assert se.cast_stage({"phase": "none"}) is None and se.cast_stage(None) is None


def test_a_count_above_total_is_clamped_not_raised():
    assert se.cast_stage({"phase": "authoring", "authored": 99, "total": 15})["n"] == 15


def test_stage_carries_no_cast_content():
    ev = se.cast_stage({"phase": "authoring", "authored": 1, "total": 15, "names": ["secret"], "bio": "x"})
    assert set(ev) <= {"type", "v", "job", "stage", "state", "label", "n", "of", "message"}


def test_cast_progress_route_attaches_the_stage_and_the_browser_shape_allows_authored():
    src = inspect.getsource(orwell_routes)
    assert "stage_events.cast_stage(raw)" in src
    assert "\"stage\": {\"type\": _T" in src


def test_chat_stream_sends_the_turn_stage_after_the_status_frame():
    src = inspect.getsource(chat_routes)
    i = src.index("'type': 'status', 'stage': 'thinking'")
    assert "_stage_events.stage_event('turn', 'thinking')" in src[i:i + 600]


def test_the_casting_cue_and_index_use_the_shared_component():
    root = __import__("pathlib").Path(__file__).resolve().parent.parent / "static"
    onboarding = (root / "js" / "orwellOnboarding.js").read_text()
    assert 'P.create({ id: "cast"' in onboarding and "isStageEvent(p.stage)" in onboarding
    index = (root / "index.html").read_text()
    assert index.index("orwellProgress.js") < index.index("orwellProgressWire.js")


def test_recap_stage_done_and_error_have_plain_words():
    ok = se.recap_stage(True)
    assert (ok["job"], ok["stage"], ok["state"], ok["label"]) == ("recap", "writing", "done", "Writing the recap")
    bad = se.recap_stage(False)
    assert bad["state"] == "error" and bad["message"] == "The recap could not be written. Try again."
    assert se.recap_stage(False, "Nope.")["message"] == "Nope."


def test_recap_route_carries_the_stage_on_success_and_on_failure():
    src = inspect.getsource(orwell_routes)
    assert '"stage": _recap_stage(True)' in src and '{"recap": None, "stage": _recap_stage(False)}' in src
    assert "_STAGE_EVENT_SHAPE" in src

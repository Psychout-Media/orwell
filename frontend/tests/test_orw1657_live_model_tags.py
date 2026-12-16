"""ORW-1657 - the LIVE events of a turn (the stream, the mirror and the resume replay all read the same run buffer) carry no `model` / `requested_model` tag for a player in the game build; an admin's are untouched.

Roles only: no names. The strip is `core.models.viewer_stream_chunk`, the one funnel `_safe_stream` (chat_routes) passes every chunk through.
"""
import json
import pathlib

from core.models import viewer_stream_chunk

_METRICS = 'data: ' + json.dumps({"type": "metrics", "data": {"model": "the-model", "requested_model": "the-requested", "tokens": 12}}) + "\n\n"
_ACTUAL = 'data: ' + json.dumps({"type": "model_actual", "requested_model": "the-requested", "model": "the-model"}) + "\n\n"
_INFO = 'data: ' + json.dumps({"type": "model_info", "model": "the-model", "requested_model": "the-requested", "suffix": "s"}) + "\n\n"
_PROSE = 'data: ' + json.dumps({"delta": "A model of the house sits on the table."}) + "\n\n"
_FALLBACK = 'data: ' + json.dumps({"type": "fallback", "selected_model": "the-chosen", "answered_by": "the-other", "reason": "timeout"}) + "\n\n"
_OTHER = 'data: ' + json.dumps({"type": "usage", "data": {"model": "x-usage"}}) + "\n\n"


def _ev(chunk):
    return json.loads(chunk[6:])


def test_a_player_sees_no_model_tag_on_the_live_events():
    m = _ev(viewer_stream_chunk(_METRICS, admin=False))
    assert m["data"] == {"tokens": 12}, "the metrics keep everything but the two tags"
    for c in (_ACTUAL, _INFO):
        out = viewer_stream_chunk(c, admin=False)
        assert "model" not in _ev(out) and "requested_model" not in _ev(out)
        assert "the-model" not in out and "the-requested" not in out
    assert _ev(viewer_stream_chunk(_INFO, admin=False))["suffix"] == "s"


def test_an_admin_and_every_other_chunk_pass_through_byte_for_byte():
    for c in (_METRICS, _ACTUAL, _INFO):
        assert viewer_stream_chunk(c, admin=True) == c
    for c in (_PROSE, _OTHER, "data: [DONE]\n\n", ": keepalive\n\n", "event: error\ndata: {}\n\n"):
        assert viewer_stream_chunk(c, admin=False) == c, "prose that mentions a model, a non-model event and the terminators are untouched"


def test_the_one_stream_funnel_applies_it():
    src = (pathlib.Path(__file__).resolve().parent.parent / "routes" / "chat_routes.py").read_text(encoding="utf-8")
    funnel = src[src.index("async def _safe_stream()"):]
    funnel = funnel[:funnel.index("return _PreparedChatTurn")]
    assert "viewer_sees_operator_details(request)" in funnel and "viewer_stream_chunk(chunk, admin=_see_operator)" in funnel
    assert "yield chunk\n" not in funnel, "no chunk leaves the funnel unfiltered"


def test_a_player_gets_no_fallback_notice_and_an_admin_keeps_it():
    """ORW-1668: the 'chosen model failed, another answered' notice breaks the show: dropped for a player (the funnel yields nothing), byte for byte for an admin."""
    assert viewer_stream_chunk(_FALLBACK, admin=False) is None
    assert viewer_stream_chunk(_FALLBACK, admin=True) == _FALLBACK
    src = (pathlib.Path(__file__).resolve().parent.parent / "routes" / "chat_routes.py").read_text(encoding="utf-8")
    assert "if _shown is not None" in src, "the funnel skips a dropped chunk, it never yields None"

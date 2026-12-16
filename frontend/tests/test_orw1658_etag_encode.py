"""ORW-1658: the HUD ETag response renders plain JSON straight (no pure-Python jsonable_encoder walk on the event loop), with the same bytes and ETag, and still encodes what is not plain JSON."""
import datetime
import importlib

from fastapi.encoders import jsonable_encoder
from starlette.responses import JSONResponse

routes = importlib.import_module("routes.orwell_routes")


class _Req:
    headers: dict = {}


def test_plain_json_has_the_same_bytes_as_the_encoder_path():
    body = {"cast": [{"id": f"npc:{i}", "facts": [{"a": j, "b": "é", "c": [1.5, None, True]} for j in range(5)]} for i in range(4)], "n": 3}
    got = routes._etag_json_response(_Req(), body)
    assert got.body == JSONResponse(content=jsonable_encoder(body)).body


def test_a_date_still_encodes():
    body = {"at": datetime.date(2026, 1, 2), "ids": {"a", "a"}}
    got = routes._etag_json_response(_Req(), body)
    assert b"2026-01-02" in got.body


def test_the_render_is_the_fast_path_for_plain_json(monkeypatch):
    def boom(_):
        raise AssertionError("jsonable_encoder walked plain JSON")
    import fastapi.encoders as enc
    monkeypatch.setattr(enc, "jsonable_encoder", boom)
    routes._etag_json_response(_Req(), {"a": [1, 2, {"b": "c"}]})

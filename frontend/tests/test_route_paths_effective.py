"""src.route_paths sees an included router's effective (prefixed) routes on any FastAPI version.

FastAPI >= 0.137 keeps an included router as a single wrapper entry in app.routes, so a flat
`r.path` scan missed every included route; codex's cookbook serve/cached lookup fell to its 503.
"""
from fastapi import APIRouter, FastAPI

from src.route_paths import find_endpoint, iter_effective_routes


def _app():
    r = APIRouter(prefix="/api/model")

    @r.post("/serve")
    async def serve():
        return {"ok": True}

    app = FastAPI()
    app.include_router(r)
    return app, serve


def test_included_routes_are_listed_with_their_prefixed_path():
    app, _ = _app()
    assert "/api/model/serve" in {getattr(x, "path", None) for x in iter_effective_routes(app.routes)}


def test_find_endpoint_returns_the_original_handler_on_an_app_and_on_a_router():
    app, serve = _app()
    assert find_endpoint(app.routes, "POST", "/api/model/serve") is serve
    assert find_endpoint(app.routes, "GET", "/api/model/serve") is None
    assert find_endpoint(app.routes, "POST", "/api/model/nope") is None


def test_codex_uses_the_effective_route_walk():
    import inspect
    import routes.codex_routes as cr
    src = inspect.getsource(cr)
    assert "for route in app.routes" not in src
    assert src.count("find_route_endpoint(request.app.routes") == 3

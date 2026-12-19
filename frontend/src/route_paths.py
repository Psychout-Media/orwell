"""Version-robust walk over an app's (or router's) routes.

FastAPI >= 0.137 keeps an included router as one wrapper entry in ``app.routes`` (a private
``_IncludedRouter`` with no ``.path``) and calls the route list an internal detail. Its public
replacement is ``fastapi.routing.iter_route_contexts``, whose items carry the effective (prefixed)
``path``, ``methods`` and ``endpoint``. Older FastAPI has no such function and flattens included
routes into ``app.routes``, so there the plain list is already the effective one.
"""
from __future__ import annotations

from typing import Any, Iterable, Iterator

try:  # FastAPI >= 0.137.2
    from fastapi.routing import iter_route_contexts as _iter_route_contexts
except ImportError:  # pragma: no cover - older FastAPI flattens included routers itself
    _iter_route_contexts = None


def iter_effective_routes(routes: Iterable[Any]) -> Iterator[Any]:
    """Yield every route with its effective ``path``/``methods``/``endpoint``, included routers expanded."""
    if _iter_route_contexts is None:
        yield from routes
    else:
        yield from _iter_route_contexts(list(routes))


def find_endpoint(routes: Iterable[Any], method: str, path: str):
    """The endpoint serving ``method path`` among ``routes`` (effective paths), or None."""
    for route in iter_effective_routes(routes):
        if getattr(route, "path", None) == path and method in (getattr(route, "methods", None) or set()):
            return route.endpoint
    return None

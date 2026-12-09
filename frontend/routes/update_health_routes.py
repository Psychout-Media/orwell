"""ORW-1475: the one thing an in-place update asks a new front end to DO (everything else it asks is read-only, in admin_health_routes): play one model-free turn."""
from fastapi import APIRouter, Request

from core.middleware import is_trusted_loopback, require_admin
from src import health_turn

PATH = "/api/admin/update-health-turn"


def setup_update_health_routes() -> APIRouter:
    router = APIRouter()

    @router.post(PATH)
    async def update_health_turn(request: Request):
        """A reserved account, no model call, the chat deleted afterwards. Direct loopback only (the update has no login), else the admin check."""
        if not is_trusted_loopback(request):
            require_admin(request)
        return await health_turn.run(request.app.state.session_manager)

    return router

"""ORW-179: a REAL admin credential for route tests, in place of the retired loopback internal token.

``install_session_auth(app, tmp_path)`` gives a bare FastAPI test app what the real app has: a real
``core.auth.AuthManager`` (on a temp auth file) on ``app.state.auth_manager``, and the cookie-session
step of app.py's AuthMiddleware (a valid ``orwell_session`` cookie -> ``request.state.current_user``;
any other request carries no user). Routes then decide admin the way production does:
``auth_manager.is_admin(current_user)``. Roles only: the accounts are invented probes.
"""
from __future__ import annotations

from core.auth import AuthManager

SESSION_COOKIE = "orwell_session"   # routes/auth_routes.SESSION_COOKIE (pinned below)
ADMIN, PLAYER = "probe-admin", "probe-player"
_PASSWORD = "a-long-enough-probe-password"


def install_session_auth(app, tmp_path, mgr=None):
    """Returns ``(admin_cookies, player_cookies)``: a logged-in admin session and a logged-in non-admin one.
    ``mgr``: an AuthManager the test already built (else a fresh one on ``tmp_path``)."""
    mgr = mgr or AuthManager(auth_path=str(tmp_path / "auth.json"))
    mgr.create_user(ADMIN, _PASSWORD, is_admin=True)
    mgr.create_user(PLAYER, _PASSWORD, is_admin=False)
    app.state.auth_manager = mgr

    @app.middleware("http")
    async def _session_auth(request, call_next):   # app.py AuthMiddleware, the cookie-session branch
        token = request.cookies.get(SESSION_COOKIE)
        if mgr.validate_token(token):
            request.state.current_user = mgr.get_username_for_token(token)
        return await call_next(request)

    admin = mgr.create_session(ADMIN, _PASSWORD)
    player = mgr.create_session(PLAYER, _PASSWORD)
    assert admin and player and mgr.is_admin(ADMIN) and not mgr.is_admin(PLAYER)
    return {SESSION_COOKIE: admin}, {SESSION_COOKIE: player}

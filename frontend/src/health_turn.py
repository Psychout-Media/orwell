"""ORW-1475: one real turn on a new front end before players are given to it, with no model call.

An in-place update starts the new front end beside the live one. Answering a health route does not prove it can play: so, before it gets the public port, the update
asks it for a TURN. The turn runs the same producer a socket turn runs (the chat pipeline: chat history written to the database, the game framing read from the engine,
the agent loop, the streamed reply, the saved message), for a reserved account that is not in a game. The only thing replaced is the model: every text-model call made
inside this turn, and by any task it starts, answers from here (``canned_reply``), so it costs nothing. The chat it makes is deleted afterwards.

Not exercised: the model provider, the socket handshake and login, and a started game (the engine's own game loop is checked separately, ``POST /ops/selftest``).
"""
import asyncio
import contextvars
import json
import logging
import uuid
from typing import Optional

logger = logging.getLogger(__name__)

HEALTH_USER = "orwell-health-check"
# ORW-1593: owners that are not a player and never have a game or endpoints (the update's health turn, and the internal/system stamps the app gives its own calls).
# Their turns must not count as soft failures. None / "" are NOT here: with auth off that is the real player.
SYNTHETIC_OWNERS = frozenset({HEALTH_USER, "internal-tool", "api", "demo", "system"})


def is_synthetic_owner(owner) -> bool:
    return isinstance(owner, str) and owner in SYNTHETIC_OWNERS


REPLY = "This is the update health check."
_canned: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("orwell_health_canned", default=None)


def canned_reply() -> Optional[str]:
    """The text a model call must answer with, or None outside a health turn."""
    return _canned.get()


def canned_stream() -> tuple:
    return (f"data: {json.dumps({'delta': _canned.get()})}\n\n", "data: [DONE]\n\n")


async def _drain(session_id: str) -> Optional[str]:
    """Run the turn; None when it played, else why not."""
    from routes import ws_routes
    factory = ws_routes._turn_stream_factory
    if factory is None:
        return "no turn producer is wired"
    frame = {"message": "Health check.", "clientMsgId": f"health-{uuid.uuid4().hex}", "mode": "agent"}
    text, saved = "", False
    async for chunk in factory(frame, session_id, HEALTH_USER):
        if chunk.startswith("event: error"):
            return "the turn ended in an error: " + chunk.split("data:", 1)[-1].strip()[:200]
        if not chunk.startswith("data: "):
            continue
        try:
            event = json.loads(chunk[6:])
        except ValueError:
            continue
        if event.get("delta") and not event.get("thinking"):
            text += event["delta"]
        saved = saved or event.get("type") == "message_saved"
    if "health check" not in text:
        return f"no reply reached the stream ({text[:80]!r})"
    return None if saved else "the reply was not saved"


async def run(session_manager, timeout_s: float = 40.0) -> dict:
    session_id = f"health-{uuid.uuid4().hex}"
    token = _canned.set(REPLY)
    why: Optional[str] = None
    try:
        session_manager.create_session(session_id, "update health check", "http://127.0.0.1:9/v1/chat/completions", "health-check", owner=HEALTH_USER)
        why = await asyncio.wait_for(_drain(session_id), timeout_s)
    except asyncio.TimeoutError:
        why = f"no reply within {timeout_s:.0f} s"
    except Exception as exc:  # noqa: BLE001  # failsoft-ok: update-health-turn (the failure IS the answer: ok=false stops the update)
        logger.exception("[health-turn] failed")
        why = f"{type(exc).__name__}: {exc}"[:200]
    finally:
        _canned.reset(token)
        try:
            session_manager.delete_session(session_id)
        except Exception as exc:  # failsoft-ok: a leftover empty chat of a reserved account is harmless
            logger.warning("[health-turn] could not delete its chat: %s", exc)
    return {"ok": why is None, **({} if why is None else {"reason": why})}

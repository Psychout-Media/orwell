"""ORW-1083 - push a provider alert (credit exhausted / balance low) to the operator.

The credit breaker (ORW-1019) and the balance check already record ONE soft failure per provider per 6 h (RED on the admin page).
That is only seen when somebody looks, so each of those first-in-window alerts is also sent here: one HTTP POST of a short plain-text
line to the operator's push endpoint, set by the deploy as ``ORWELL_ALERT_PUSH_URL`` (unset = no push, the admin page stays the only surface).

The rate limit is the callers' own (one alert per host or provider per 6 h), so a repeat inside the window never reaches this module.
Vault-free: the message is the provider host or name, a kind and a rounded balance; never a key, a header, a request body or player text.
Best effort and fail-soft: runs on a daemon thread, short timeout, never raises, never blocks a turn.
"""
from __future__ import annotations

import logging
import os
import threading
import urllib.request

logger = logging.getLogger(__name__)

ENV = "ORWELL_ALERT_PUSH_URL"
TIMEOUT_S = 8.0


def _post(url: str, text: str) -> None:
    try:
        req = urllib.request.Request(url, data=text.encode("utf-8"), method="POST",
                                     headers={"Content-Type": "text/plain; charset=utf-8", "Title": "Orwell provider alert"})
        with urllib.request.urlopen(req, timeout=TIMEOUT_S):  # noqa: S310 - operator-configured URL
            pass
    except Exception as e:  # failsoft-ok: a push that cannot be sent leaves the admin-page alert as the surface
        logger.warning("provider alert push failed: %s", type(e).__name__)


def push(text: str, *, sync: bool = False) -> bool:
    """Send ``text`` to the configured push URL. Returns True when a send was started (False when none is configured)."""
    url = (os.environ.get(ENV) or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        return False
    if sync:
        _post(url, text)
    else:
        threading.Thread(target=_post, args=(url, text), daemon=True, name="alert-push").start()
    return True

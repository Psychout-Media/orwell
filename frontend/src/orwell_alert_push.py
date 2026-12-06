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


STATUS_FILE = "provider-alerts.json"


def record_status(provider: str, kind: str, text: str, *, now: float | None = None) -> bool:
    """ORW-1083: write the alert to the game's own status, `<data>/ops/provider-alerts.json`, so a poller on another machine (which alone holds the Single place key) can post it. One entry per provider and kind
    (the latest text, when it first and last happened, how many times); the poller applies its own 6 h limit. The text is the same Vault-free line the push carries: no key, no header, no player text. Never raises."""
    import json
    import time
    try:
        from routes.admin_update_routes import _ops_dir
        d = _ops_dir()
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, STATUS_FILE)
        try:
            with open(path, encoding="utf-8") as fh:
                doc = json.load(fh)
            alerts = doc.get("alerts") if isinstance(doc, dict) and isinstance(doc.get("alerts"), dict) else {}
        except (OSError, ValueError):
            alerts = {}
        t = int(time.time() if now is None else now)
        key = f"{provider}:{kind}"
        prev = alerts.get(key) if isinstance(alerts.get(key), dict) else {}
        alerts[key] = {"provider": str(provider)[:80], "kind": str(kind)[:40], "text": str(text)[:280], "firstAt": int(prev.get("firstAt") or t), "lastAt": t, "count": int(prev.get("count") or 0) + 1}
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"alerts": alerts, "updatedAt": t}, fh, indent=1)
        os.replace(tmp, path)
        return True
    except Exception as e:  # failsoft-ok: the status file is a second surface; the admin page and the push stand without it
        logger.warning("provider alert status write failed: %s", type(e).__name__)
        return False


def alert(provider: str, kind: str, text: str) -> None:
    """The one door for a first-in-window provider alert: the status file (for the Single place poller) and the push (when a URL is set). Never raises."""
    record_status(provider, kind, text)
    push(text)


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

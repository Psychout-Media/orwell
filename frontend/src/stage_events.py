"""ORW-1204: the one small, stable schema for "what is the server doing right now" on a long job.

An event is a plain dict the browser's shared status component (static/js/orwellProgress.js) renders as one line:

    {"type": "stage", "v": 1, "job": "cast"|"turn"|"recap", "stage": "<id>", "label": "<text>",
     "n": <int, optional>, "of": <int, optional>, "state": "running"|"done"|"error", "message": "<plain error text, error only>"}

Counts and plain words only: no cast content, no secret state (the Vault wall holds), no timings. It rides the transports that
already exist: an SSE ``data:`` line on chat_stream (the WS leg carries the same body inside ``event.d``), and the ``stage``
field of GET /api/orwell/cast-progress (the casting interview's poll). Unknown ``type`` frames are ignored by older clients.
"""
from __future__ import annotations

from typing import Optional

SCHEMA_V = 1
JOBS = ("cast", "turn", "recap")
STATES = ("running", "done", "error")

# job -> stage id -> the plain label the player sees. The label is the whole contract; the browser adds " n/of" itself.
LABELS = {
    "turn": {
        "accepted": "Your message arrived",
        "thinking": "The house is reacting",
        "writing": "Writing the scene",
    },
    "cast": {
        "cast": "Setting up your season",  # ORW-1205: the skeleton, house and identity, before any profile
        "authoring": "Building your cast",
        "checking": "Checking the cast together",  # ORW-1454: every card written; the whole-cast passes run before the photos
        "retrying": "A cast step hit a snag, trying again",
        "faces": "Taking screen-test photos",
        "world": "Catching up on the outside world",  # ORW-1205: the move-in snapshot
        "persona": "Briefing your producer",  # ORW-1212: the producer persona, held for season start
        "habits": "Settling the houseguests into the house",  # ORW-1212: the habits and house culture, held for season start
    },
    "recap": {
        "writing": "Writing the recap",
    },
}


def stage_event(job: str, stage: str, *, n: Optional[int] = None, of: Optional[int] = None,
                state: str = "running", message: Optional[str] = None, label: Optional[str] = None) -> dict:
    """Build one event. Raises ValueError on an unknown job/state or a bad count, so a typo fails in the test, not on a player."""
    if job not in JOBS:
        raise ValueError(f"unknown stage job {job!r}")
    if state not in STATES:
        raise ValueError(f"unknown stage state {state!r}")
    if not isinstance(stage, str) or not stage:
        raise ValueError("stage must be a non-empty string")
    ev = {"type": "stage", "v": SCHEMA_V, "job": job, "stage": stage, "state": state}
    text = label or LABELS.get(job, {}).get(stage)
    if text:
        ev["label"] = text
    if n is not None or of is not None:
        if n is None or of is None or of <= 0 or n < 0 or n > of:
            raise ValueError("n and of must both be given, with 0 <= n <= of and of > 0")
        ev["n"], ev["of"] = int(n), int(of)
    if state == "error":
        ev["message"] = message or "Something went wrong."
    return ev


def cast_stage(progress: Optional[dict]) -> Optional[dict]:
    """Map the counts-only cast_progress dict to a stage event, or None when there is nothing to say (no warm yet)."""
    if not isinstance(progress, dict):
        return None
    phase = progress.get("phase")
    total = int(progress.get("total") or 0)
    r = progress.get("readiness")  # ORW-1205: the first pending move-in stage, with its own counts
    if phase == "ready" and not (isinstance(r, dict) and r.get("stage") in ("world", "persona", "habits")):
        if progress.get("photosOff"):  # ORW-1770: photos are off by configuration; done, with no photo count claimed
            return stage_event("cast", "faces", state="done")
        return stage_event("cast", "faces", n=total, of=total, state="done") if total else stage_event("cast", "faces", state="done")
    if phase in (None, "none") or total <= 0:
        return None
    if phase == "retrying":
        return stage_event("cast", "retrying")
    if isinstance(r, dict) and r.get("stage") in ("cast", "profiles", "checking", "photos", "world", "persona", "habits"):
        sid = {"profiles": "authoring", "photos": "faces"}.get(r["stage"], r["stage"])
        n, of = r.get("done"), r.get("total")
        if isinstance(n, int) and isinstance(of, int) and 0 <= n <= of and of > 0:
            return stage_event("cast", sid, n=n, of=of)
        return stage_event("cast", sid)
    if phase == "authoring":
        _n = max(int(progress.get("written") or 0), int(progress.get("authored") or 0))  # ORW-1454: written cards count now
        return stage_event("cast", "authoring", n=min(_n, total), of=total)
    if phase == "retrying":
        return stage_event("cast", "retrying")
    if phase == "faces":
        return stage_event("cast", "faces", n=min(int(progress.get("faces") or 0), total), of=total)
    return None


def recap_stage(ok: bool, message: Optional[str] = None) -> dict:
    """The recap route's stage event: done when the recap was built, an error with plain words when it could not be."""
    if ok:
        return stage_event("recap", "writing", state="done")
    return stage_event("recap", "writing", state="error", message=message or "The recap could not be written. Try again.")

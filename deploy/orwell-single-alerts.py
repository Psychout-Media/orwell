#!/usr/bin/env python3
"""ORW-1083: post the game's provider alerts (out of credit, balance low) to Single place, one outcome item per provider and kind per 6 hours.

The game box cannot hold the Single place key, so the game only writes its alerts to `data/ops/provider-alerts.json` (frontend/src/orwell_alert_push.py). This poller runs where the key lives, reads that
file through a command you give it, and posts new alerts through the ask-single tool. It holds no key itself and prints none.

  ORWELL_ALERTS_SOURCE_CMD   a shell command that prints the status file (for example an ssh or `pct exec` that cats it)
  ORWELL_ASK_SINGLE          the ask-single tool (default: tools/ask-single.py next to this checkout's coordinator lane)
  ORWELL_ALERTS_STATE        where this poller keeps what it posted (default ~/.local/state/orwell-single/provider-alerts.json)

Run it from a timer (every 10 to 30 minutes). Exit 0 on success (posts or nothing to post), 2 when the source cannot be read.
"""
import json
import os
import subprocess
import sys
import time

WINDOW_S = 6 * 3600
MAX_POSTS_PER_RUN = 3  # the relay allows 12 posts an hour and 15 pushes a day; a provider outage never needs more


def read_source(cmd: str):
    p = subprocess.run(cmd, shell=True, capture_output=True, timeout=60)  # noqa: S602 - operator-configured command
    if p.returncode != 0:
        return None
    try:
        doc = json.loads(p.stdout.decode("utf-8"))
    except ValueError:
        return None
    alerts = doc.get("alerts") if isinstance(doc, dict) else None
    return alerts if isinstance(alerts, dict) else None


def load_state(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def due(alerts: dict, state: dict, now: float) -> list:
    """The alert keys to post now: the game raised it again since the last post AND the last post is more than 6 hours old (or there was none)."""
    out = []
    for key, a in sorted(alerts.items()):
        if not isinstance(a, dict):
            continue
        last_posted = state.get(key) or {}
        seen_at = int(a.get("lastAt") or 0)
        if seen_at <= int(last_posted.get("alertAt") or 0):
            continue  # nothing new since the last post
        if now - float(last_posted.get("postedAt") or 0) < WINDOW_S:
            continue  # one per provider and kind per 6 h
        out.append(key)
    return out


def plain(text: str) -> str:
    """Single place wants plain words, under 300 characters, no question marks."""
    return " ".join(str(text).replace("?", "").split())[:280]


def main(argv=None) -> int:
    cmd = os.environ.get("ORWELL_ALERTS_SOURCE_CMD", "").strip()
    tool = os.environ.get("ORWELL_ASK_SINGLE", "").strip() or "ask-single.py"
    state_path = os.path.expanduser(os.environ.get("ORWELL_ALERTS_STATE", "~/.local/state/orwell-single/provider-alerts.json"))
    if not cmd:
        print("ORWELL_ALERTS_SOURCE_CMD is not set", file=sys.stderr)
        return 2
    alerts = read_source(cmd)
    if alerts is None:
        print("could not read the game's alert status", file=sys.stderr)
        return 2
    state = load_state(state_path)
    now = time.time()
    posted = 0
    for key in due(alerts, state, now)[:MAX_POSTS_PER_RUN]:
        a = alerts[key]
        r = subprocess.run([sys.executable, tool, "ask", "--kind", "outcome", "--to", "kevin", "--card", "ORW-1083", "--question", plain(a.get("text", "")), "--detail", f"Provider {a.get('provider', '')}, {a.get('kind', '')}."],
                           capture_output=True, timeout=120)
        if r.returncode not in (0, 3):  # 3 = queued in the outbox, which ask-single flushes later: counts as posted
            print(f"post failed for {key} (exit {r.returncode})", file=sys.stderr)
            continue
        state[key] = {"alertAt": int(a.get("lastAt") or 0), "postedAt": now}
        posted += 1
    os.makedirs(os.path.dirname(state_path), exist_ok=True)
    tmp = state_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh)
    os.replace(tmp, state_path)
    print(f"posted {posted}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

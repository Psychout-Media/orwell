#!/usr/bin/env python3
"""ORW-1290 criterion 4, the played probe: on a running dev game, type "come with me to the kitchen, <houseguest>" and then "yes" to the reply; both must end up in the kitchen.

The app and its model stay as they are; this only plays two turns through the real WebSocket turn route and reads the presence view. NO key is read, passed or printed: the game's auth (if any) comes in
as a header the caller sets, e.g. ORWELL_PROBE_HEADERS='{"Cookie": "..."}'. Run it only against a game that is mid-season, the player free to move, in a room that is not the kitchen, with a houseguest present.
Usage: cd frontend && python3 scripts/_verify_move_with_live.py --fe http://127.0.0.1:7000 [--session <chat session id>] [--room kitchen]
Exit 0 and a JSON verdict line on success; exit 1 with the reason otherwise (nothing is asserted about the narration's words, only about where the engine put people). Roles only."""
import argparse
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tests"))


def _get(fe: str, path: str, headers: dict):
    req = urllib.request.Request(fe.rstrip("/") + path, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def where(fe: str, headers: dict) -> dict:
    w = _get(fe, "/api/orwell/whereabouts", headers)
    w = w.get("whereabouts", w) if isinstance(w, dict) else {}
    return {"room": str(w.get("room") or "").lower(), "present": [p for p in (w.get("present") or []) if isinstance(p, dict)]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fe", required=True)
    ap.add_argument("--session", default="")
    ap.add_argument("--room", default="kitchen")
    a = ap.parse_args()
    headers = json.loads(os.environ.get("ORWELL_PROBE_HEADERS") or "{}")
    from _ws_turn_driver import ws_turn
    start = where(a.fe, headers)
    if start["room"] == a.room or not start["present"]:
        print(json.dumps({"ok": False, "reason": "the probe needs a free player outside the target room with a houseguest present", "start": start["room"]}))
        return 1
    who = start["present"][0]
    sid = a.session or _get(a.fe, "/api/orwell/game-session", headers).get("id", "")
    if not sid:
        print(json.dumps({"ok": False, "reason": "no game session id"}))
        return 1
    turn1 = ws_turn(a.fe, sid, f"Come with me to the {a.room}, {who.get('name')}.", headers=headers, timeout=240)
    mid = where(a.fe, headers)
    turn2 = None
    if not (mid["room"] == a.room and any(p.get("id") == who.get("id") for p in mid["present"])):
        turn2 = ws_turn(a.fe, sid, "Yes.", headers=headers, timeout=240)
    end = where(a.fe, headers)
    together = end["room"] == a.room and any(p.get("id") == who.get("id") for p in end["present"])
    print(json.dumps({"ok": bool(together), "playerRoom": end["room"], "houseguestWithPlayer": together, "replied": [bool(turn1.get("done")), bool(turn2 and turn2.get("done"))]}))
    return 0 if together else 1


if __name__ == "__main__":
    sys.exit(main())

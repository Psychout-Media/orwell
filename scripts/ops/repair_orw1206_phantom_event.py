#!/usr/bin/env python3
"""ORW-1206 one-off repair: take out of an engine save every event, and every houseguest soul.memory line, that
names a person who is not on that save's roster.

Prod 2026-12-01: a scene fold staged on season 1's last turn settled into season 2 (chat 9faff772) as
`evt:mcp:29`, "The player pulled <season 1 houseguest> aside ...", and the engine spread the line into 11 new
houseguests' memories. The code fix (ORW-1206) stops new ones; this script cleans a save that already has one.

Which names count as "not on the roster": every name in the user's recent-seasons ledger
(`frontend/data/orwell_recent_seasons.json`, `--recent-seasons` + `--user`) and every `--name` given, minus the
save's own cast (house.npcs + house.player). A returner is on the roster and is never touched.

Modes:
  * tombstone (default): the event keeps its slot and id (the engine mints the next id from the event COUNT, so
    deleting one would make the next event reuse an existing id). Its content becomes a neutral line, it is hidden
    and its witness set is the player only. The memory lines are removed.
  * remove: the event is deleted outright (only safe when the engine will not record into this save again).

Safety: dry run by default (prints counts, writes nothing). `--apply` writes the save in place through a temp file
and an atomic rename, after copying the original to `<save>.orw1206.bak` (kept if one already exists). Run it only
with the engine STOPPED, a container snapshot taken, and the player idle (ORW-1206 acceptance). Idempotent: a
second run finds nothing. Prints counts and event ids only; never content or player chat.

    python3 repair_orw1206_phantom_event.py SAVE.json --recent-seasons orwell_recent_seasons.json --user <account>
    python3 repair_orw1206_phantom_event.py SAVE.json --name "First Last" --apply
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys

TOMBSTONE = "(removed by the ORW-1206 repair: a scene from an earlier season)"
_SENTENCE_START = re.compile(r"(?:^|[.!?:;\"“]\s*|\n\s*)$")


def mentions(text: str, full_name: str, first_ok: bool) -> bool:
    """The same rule as frontend/src/orwell_roster_guard.py: the full name (any case), or the first name alone
    (exact case, whole word, not sentence-initial) when no current houseguest shares it."""
    if re.search(r"(?<![\w'])" + re.escape(full_name) + r"(?![\w'])", text, re.I):
        return True
    first = full_name.split()[0] if full_name.split() else ""
    if not first_ok or len(first) < 3:
        return False
    return any(not _SENTENCE_START.search(text[:m.start()])
               for m in re.finditer(r"(?<![\w'])" + re.escape(first) + r"(?![\w'])", text))


def roster_names(save: dict) -> list:
    house = save.get("house") if isinstance(save.get("house"), dict) else {}
    people = list(house.get("npcs") or []) + [house.get("player")]
    return [p["name"] for p in people if isinstance(p, dict) and isinstance(p.get("name"), str) and p["name"].strip()]


def former_names(path: str | None, user: str | None, extra: list) -> list:
    names = list(extra or [])
    if path:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        rec = data.get(user or "default") if isinstance(data, dict) else None
        for season in (rec or {}).get("seasons") or []:
            names.extend(n for n in (season.get("names") or []) if isinstance(n, str))
    return list(dict.fromkeys(n.strip() for n in names if n.strip()))


def outsiders(former: list, roster: list) -> list:
    """(name, first_ok) for every former name not on the roster."""
    cur_full = {r.casefold() for r in roster}
    cur_tokens = {t.casefold() for r in roster for t in r.split()}
    return [(n, n.split()[0].casefold() not in cur_tokens) for n in former if n.casefold() not in cur_full]


def names_outsider(text, outs) -> bool:
    return isinstance(text, str) and any(mentions(text, n, ok) for n, ok in outs)


def repair(save: dict, outs: list, mode: str) -> dict:
    """Mutates `save`; returns the counts."""
    counts = {"events_matched": 0, "events_tombstoned": 0, "events_removed": 0, "memory_lines_removed": 0,
              "houseguests_touched": 0, "event_ids": []}
    events = save.get("events") if isinstance(save.get("events"), list) else []
    kept = []
    for e in events:
        if isinstance(e, dict) and e.get("content") != TOMBSTONE and names_outsider(e.get("content"), outs):
            counts["events_matched"] += 1
            counts["event_ids"].append(str(e.get("id")))
            if mode == "remove":
                counts["events_removed"] += 1
                continue
            e["content"] = TOMBSTONE
            e["hidden"] = True
            e["witnessSet"] = ["player"]
            e.pop("interactionKind", None)
            counts["events_tombstoned"] += 1
        kept.append(e)
    if "events" in save:
        save["events"] = kept
    house = save.get("house") if isinstance(save.get("house"), dict) else {}
    for p in list(house.get("npcs") or []) + [house.get("player")]:
        soul = p.get("soul") if isinstance(p, dict) else None
        mem = soul.get("memory") if isinstance(soul, dict) else None
        if not isinstance(mem, list):
            continue
        new = [m for m in mem if not names_outsider(m, outs)]
        if len(new) != len(mem):
            counts["memory_lines_removed"] += len(mem) - len(new)
            counts["houseguests_touched"] += 1
            soul["memory"] = new
    return counts


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("save")
    ap.add_argument("--recent-seasons", help="frontend/data/orwell_recent_seasons.json (read only)")
    ap.add_argument("--user", default="default", help="the ledger key (the account name)")
    ap.add_argument("--name", action="append", default=[], help="a former houseguest's full name (repeatable)")
    ap.add_argument("--mode", choices=("tombstone", "remove"), default="tombstone")
    ap.add_argument("--apply", action="store_true", help="write the save (default: dry run, nothing written)")
    a = ap.parse_args(argv)
    with open(a.save, encoding="utf-8") as f:
        save = json.load(f)
    roster = roster_names(save)
    if not roster:
        print("refused: the save has no roster (house.npcs / house.player)", file=sys.stderr)
        return 2
    former = former_names(a.recent_seasons, a.user, a.name)
    outs = outsiders(former, roster)
    counts = repair(save, outs, a.mode)
    print(json.dumps({"dry_run": not a.apply, "mode": a.mode, "roster_size": len(roster),
                      "former_names_checked": len(outs), **counts}, indent=2))
    if a.apply and (counts["events_matched"] or counts["memory_lines_removed"]):
        bak = a.save + ".orw1206.bak"
        if not os.path.exists(bak):
            shutil.copy2(a.save, bak)
        tmp = a.save + ".orw1206.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(save, f, separators=(",", ":"))
        shutil.copymode(a.save, tmp)
        st = os.stat(a.save)
        try:
            os.chown(tmp, st.st_uid, st.st_gid)  # run as root in the container: the engine's user must still own the save
        except PermissionError:
            pass
        os.replace(tmp, a.save)
        print(f"written: {a.save} (original kept at {bak})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

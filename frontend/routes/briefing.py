"""ORW-409 slice 2: the ONE hard-fact briefing for a narrator turn.

Built once from a single engine board read taken AFTER every engine write of the turn (player move, turnIn, advance, hang out). Every block that restates a hard fact (part of day, the next event
and whether it is due, where the player is, who is present, who is asleep) reads it from here instead of computing its own, so two blocks cannot disagree. Pure, Vault-free (the board it reads
is the public player view) and fail-open: a missing field is "" / None / (), and a block that gets nothing keeps today's behaviour.

Under the zero-clocks setting no clock number is ever produced: the part of day comes from the band, never the label.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Optional


def _names(v: Any) -> tuple:
    out = []
    for x in v or []:
        n = x.get("name") if isinstance(x, dict) else x
        if isinstance(n, str) and n.strip():
            out.append(n.strip())
    return tuple(out)


@dataclass(frozen=True)
class Briefing:
    part_of_day: str = ""        # "evening", "early morning": the spoken band; "" when the clock is dormant
    next_event: str = ""         # the engine's next scheduled milestone key ("hoh-competition")
    next_day: str = ""           # "today" | "tomorrow" | "" (no schedule)
    next_part: str = ""          # the part of day the next event is scheduled for
    due: Optional[bool] = None   # True/False from the day schedule; None when there is no schedule (never judge)
    location: str = ""
    present: tuple = ()
    asleep: tuple = ()
    commitments: tuple = ()      # open promises: reserved. The commitments the narrator sees are rendered by the ENGINE's own brief (ORW-407); the front end builds no prompt line for them
    day: Optional[int] = None    # the in-game day number (`dayNumber`); None when the clock is dormant
    minutes_until: Optional[int] = None  # whole in-game minutes to the next event (`daySchedule.minutesUntil`); never spoken under zero clocks
    location_name: str = ""      # ORW-466: this season's themed name for `location` ("the Coral Reef Room"); "" without a house theme

    @property
    def awake_present(self) -> tuple:
        """Who is in the player's room AND awake: a sleeper is never "present" for a block that has them come, go or talk."""
        return tuple(n for n in self.present if n not in self.asleep)

    def when(self, default: str) -> str:
        """The in-fiction "when" of the next event: "tomorrow <part>" / "this <part>"; `default` when the schedule names no part."""
        if self.next_day == "tomorrow":
            return f"tomorrow {self.next_part}" if self.next_part else "tomorrow"
        return f"this {self.next_part}" if self.next_part else default

    @classmethod
    def from_schedule(cls, ds: Any) -> "Briefing":
        """A briefing holding only the schedule facts of a `daySchedule` view (for a caller that has the schedule but not the whole board)."""
        if not isinstance(ds, dict):
            return cls()
        due = ds.get("due") if isinstance(ds.get("due"), bool) else None
        mu = ds.get("minutesUntil")
        mu = mu if isinstance(mu, int) and not isinstance(mu, bool) else None
        return cls(next_event=str(ds.get("next") or ""), next_day="tomorrow" if ds.get("tomorrow") else "today", next_part=str(ds.get("phase") or ""), due=due, minutes_until=mu)


def _part_of_day(board: dict, zero_clocks: bool) -> str:
    if zero_clocks:
        from src.zero_clocks import band_label
        lab = band_label(board.get("clockLabel"))
        if lab:
            return lab.split(",")[0].strip()
    tod = board.get("timeOfDay")
    return tod.strip().replace("-", " ") if isinstance(tod, str) else ""


def build_briefing(board: Any, zero_clocks: Optional[bool] = None) -> Briefing:
    """The briefing for this turn from one board (`getGameState` view). Never raises; a non-dict board gives an empty briefing."""
    if not isinstance(board, dict):
        return Briefing()
    if zero_clocks is None:
        from src.zero_clocks import zero_clocks_on
        zero_clocks = zero_clocks_on()
    sched = Briefing.from_schedule(board.get("daySchedule"))
    dn = board.get("dayNumber")
    w = board.get("whereabouts") if isinstance(board.get("whereabouts"), dict) else {}
    rn = w.get("roomNames") if isinstance(w.get("roomNames"), dict) else {}
    themed = rn.get(str(w.get("room") or ""))
    return Briefing(
        location_name=themed.strip() if isinstance(themed, str) else "",
        part_of_day=_part_of_day(board, bool(zero_clocks)),
        next_event=sched.next_event, next_day=sched.next_day, next_part=sched.next_part, due=sched.due, minutes_until=sched.minutes_until,
        day=dn if isinstance(dn, int) and not isinstance(dn, bool) and dn > 0 else None,
        location=str(w.get("room") or ""), present=_names(w.get("present")), asleep=_names(board.get("asleep")),
    )


def unify_part_of_day_lines(prompt: str, b: Briefing) -> str:
    """The engine's GAME CONTEXT states the part of day twice under zero clocks ("- Time of day: <raw phase>" and "- Part of the day: <band>"), and the two can differ (late night / early morning).
    When both are present: drop the "Time of day" line and make the "Part of the day" line name the briefing's band. Otherwise unchanged."""
    import re
    if not isinstance(prompt, str) or not b.part_of_day:
        return prompt
    tod = re.search(r"^- Time of day:[^\n]*\n", prompt, re.MULTILINE)
    # review of #2722: the engine's real line carries the day ("- Part of the day: small hours, Day 5 (engine truth)."): keep that suffix, replace only the band
    pod = re.search(r"^(- Part of the day: )[A-Za-z -]+?((?:, Day \d+)?)(?=\s*[(.])", prompt, re.MULTILINE)
    if not (tod and pod):
        return prompt
    out = prompt[:pod.start()] + pod.group(1) + b.part_of_day + pod.group(2) + prompt[pod.end():]
    return re.sub(r"^- Time of day:[^\n]*\n", "", out, count=1, flags=re.MULTILINE)


_MOVE_CUE_RE = re.compile(r"\n*MOVEMENT IN THE ROOM[^\n]*(?:\n(?!\n)[^\n]*)*")


def drop_movement_cue(prompt: str) -> str:
    """Remove the "MOVEMENT IN THE ROOM" cue. After a turnIn it is stale by construction: it describes a change that happened before the player slept, and the morning block already says who is there."""
    if not isinstance(prompt, str):
        return prompt
    return _MOVE_CUE_RE.sub("", prompt, count=1)


# ---- ORW-1156: repair the presence blocks from the turn's ONE snapshot ------------------------------------------------------------------------------------------------------------------
# The engine's GAME CONTEXT is a SEPARATE read (the moment prompt) from the board the briefing is built on, and during a whole-house event (the premiere champagne circle / toast, a
# ceremony) the engine's `whereabouts.present` lists the WHOLE living house, sleepers included (GameSessionAdapter.whereaboutsBase, the house-event branch), while `status.asleep` lists the
# same houseguest as turned in. The "With you" line then named a sleeper. The briefing's `awake_present` is the one list every presence block must agree with: the engine's asleep set wins
# (a houseguest the engine lists asleep is never "with you"; only the engine waking them puts them back).
_WITH_LINE_RE = re.compile(r"^([ \t]*With you:[ \t]*)(.+?)(\.?)[ \t]*$", re.MULTILINE)
_EARSHOT_LINE_RE = re.compile(r"^([ \t]*OUT OF EARSHOT \(engine truth[^)\n]*\)[^:\n]*:[ \t]*)([^.\n]+)(\.[^\n]*)\n?", re.MULTILINE)
_YOUR_ROOM_RE = re.compile(r"^\s*Your room: (?i:the )?([^\n(]+?) \(", re.MULTILINE)
_ALONE = "no one — you have this room to yourself"


def _split_entries(s: str) -> list:
    """'A (just arrived), B (lingering, 3 turns)' -> ['A (just arrived)', 'B (lingering, 3 turns)']: split on top-level commas only (an annotation holds commas)."""
    out, depth, cur = [], 0, ""
    for ch in s:
        depth += ch == "("
        depth -= ch == ")" and depth > 0
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return [e for e in out if e]


def _entry_name(e: str) -> str:
    return re.sub(r"\s*\([^)]*\)\s*$", "", e).strip()


def _same_room(prompt: str, b: "Briefing") -> bool:
    """True when the prompt names no room, or names the briefing's room (its id or this season's themed name): the With-you line is only rebuilt for the room the briefing describes."""
    rooms = {r.strip().lower().replace(" ", "-") for r in _YOUR_ROOM_RE.findall(prompt)}
    if not rooms:
        return True
    same = {b.location.lower()}
    if b.location_name:
        same.add(re.sub(r"^the\s+", "", b.location_name, flags=re.IGNORECASE).strip().lower().replace(" ", "-"))
    return rooms <= same


def repair_presence(prompt: str, b: Optional["Briefing"]) -> tuple:
    """ORW-1156: make the prompt's "With you" (and "OUT OF EARSHOT") lines name exactly the briefing's awake people in the player's room. Returns (prompt, repairs), each repair
    {"fact": "asleep"|"presence", "detail", "reason"} for the caller to log as auto-corrected. A sleeper is dropped (reason asleep-not-with-you); a name the board does not place here is dropped
    and an awake houseguest the board does place here is added (reason with-you-from-briefing). Unchanged when there is no briefing room, the prompt names another room (the audit reports that),
    or the lines already agree. Pure; a caller logs any error (`_repair_framed_presence` records it RED)."""
    if not isinstance(prompt, str) or b is None or not b.location or not _same_room(prompt, b):
        return prompt, []
    m = _WITH_LINE_RE.search(prompt)
    if not m:
        return prompt, []
    target = list(b.awake_present)
    asleep = set(b.asleep)
    body = m.group(2).strip()
    entries = [] if body.lower().startswith("no one") else _split_entries(body)
    names = [_entry_name(e) for e in entries]
    kept = [e for e, n in zip(entries, names) if n in target]
    added = [n for n in target if n not in names]
    dropped_asleep = [n for n in names if n not in target and n in asleep]
    dropped_other = [n for n in names if n not in target and n not in asleep]
    repairs = []
    if dropped_asleep:
        repairs.append({"fact": "asleep", "reason": "asleep-not-with-you", "detail": "'With you' named houseguests the engine lists asleep; dropped: " + ", ".join(dropped_asleep)})
    if dropped_other or added:
        repairs.append({"fact": "presence", "reason": "with-you-from-briefing", "detail": "'With you' differed from the briefing's awake present list; dropped: " + (", ".join(dropped_other) or "none") + "; added: " + (", ".join(added) or "none")})
    out = prompt
    if repairs:
        new_body = ", ".join(kept + added) or _ALONE
        out = out[:m.start()] + m.group(1) + new_body + "." + out[m.end():]
    e = _EARSHOT_LINE_RE.search(out)
    if e:
        far = _split_entries(e.group(2))
        keep_far = [n for n in far if _entry_name(n) in target]
        if len(keep_far) != len(far):
            gone = [_entry_name(n) for n in far if _entry_name(n) not in target]
            repl = (e.group(1) + ", ".join(keep_far) + e.group(3) + ("\n" if e.group(0).endswith("\n") else "")) if keep_far else ""
            out = out[:e.start()] + repl + out[e.end():]
            repairs.append({"fact": "asleep" if set(gone) & asleep else "presence", "reason": "earshot-from-briefing", "detail": "'OUT OF EARSHOT' named houseguests not awake here; dropped: " + ", ".join(gone)})
    return out, repairs

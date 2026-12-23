"""ORW-1319 (TC-6.2): the approaches the PLAYER sees, on the real front-end path, land at 3 to 5 a game day.

A manual-only probe is how a two-week loss hid: the in-process driver of tests/uat/approachRate1319.test.ts never meets the S4 room-rate bound (it only applies to front-end opt-in turns), so it
read 4.5 a day while the real path gave 1.2 to 1.4. This plays a sitting, chatting player through the REAL chat route against the real engine bundle with the scripted stub model (no provider, no spend):
each game day the player walks to one room, then waits in 30-minute hang-outs until night with one plain chat line per wait, and every approach is answered with a plain line. The count is the hang-out's
`npc-approach` stop, the stop the narrator is told to show (the engine's own record of what reached the player). Nightly only (a few minutes): run by ci-nightly with ORWELL_RUN_NIGHTLY=1.
Roles only; no names are read.

  npm run build   # the engine bundle (dist/main.js)
  cd frontend && ORWELL_RUN_NIGHTLY=1 python -m pytest tests/test_orw1319_shown_approaches_real_path.py -q --timeout=0 -p no:cacheprovider
"""
from __future__ import annotations

import re

import pytest

from test_m0_3_midgen_join import STUB, _stack  # noqa: F401
from test_p0h_day1_clock_e2e import _engine, _schedule, _send, _session, _start_day
from test_a40_due_ceremony_real_loop import _fresh
from _a64_walk import _decide
from _ws_turn_driver import season_scope

pytestmark = [pytest.mark.browser, pytest.mark.nightly]

SEED = 6
FULL_DAYS = 8  # game days measured (the play-through of day 1, the premiere, is not one of them)
MIN_MINUTES = 400  # a day the player waited through most of is a full day


def test_a_sitting_chatting_player_is_approached_three_to_five_times_a_day(_stack):  # noqa: F811
    STUB.script.clear(); season_scope(f"orw1319-{SEED}"); _fresh(_stack, SEED)
    sid = _session(_stack, f"orw1319-{SEED}"); _start_day(_stack, sid, quick=False)
    days: dict[int, dict] = {}; n = 0; moved_day = None; guard = 0

    def day_of(st):
        m = re.search(r"Day (\d+)", st.get("clockLabel") or ""); return int(m.group(1)) if m else -1

    while len([d for d in days.values() if d["minutes"] >= MIN_MINUTES]) < FULL_DAYS and guard < 6000:
        guard += 1
        s, st = _schedule(_stack)
        if st.get("finished") or (st.get("player") or {}).get("status") not in (None, "active"):
            break
        if st.get("pending"):
            _decide(_stack, st["pending"]); continue
        d = day_of(st); rec = days.setdefault(d, {"minutes": 0, "approaches": 0})
        if st.get("timeOfDay") in ("night", "late-night"):
            _engine(_stack, "turnIn"); _send(_stack, sid, f"Good morning {n}.", f"w-wake-{n}"); n += 1; continue
        if isinstance(s, dict) and s.get("due"):
            _send(_stack, sid, f"Ready {n}.", f"w-due-{n}"); n += 1; moved_day = None; continue
        if moved_day != d:
            try: _engine(_stack, "moveTo", {"room": "backyard" if d % 2 == 0 else "living room"})
            except Exception: pass
            moved_day = d
        h = _engine(_stack, "hangOut", {"maxMinutes": 30})
        if not h.get("ok") or not h.get("minutes"):
            _send(_stack, sid, f"Plain chat line {n}.", f"w-{n}"); n += 1; continue
        rec["minutes"] += h.get("minutes") or 0
        sr = h.get("stopReason")
        if sr == "npc-approach":
            rec["approaches"] += 1
        # a sitting player talks: one line per half hour, and every approach is answered
        _send(_stack, sid, f"Plain chat line {n}.", f"w-{n}"); n += 1
        if sr == "pulled":
            moved_day = None

    full = {d: v["approaches"] for d, v in days.items() if v["minutes"] >= MIN_MINUTES}
    assert len(full) >= FULL_DAYS - 1, f"non-vacuous: the player waited through {len(full)} full days, {days}"
    counts = list(full.values())
    mean = sum(counts) / len(counts)
    assert max(counts) <= 5, f"no day over 5 approaches shown (TC-6.2), got {full}"
    assert mean >= 3.0, f"3 to 5 a day on the real path: mean {mean:.2f} over {full}"

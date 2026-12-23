"""ORW-1054: one in-house stretch of a season, played through the REAL front-end chat route against the real engine bundle with the scripted stub model (no provider, no spend), so
`frontend/scripts/hold_report.py` has a real journal and `app.db` to read. Test tooling only: nothing here changes front-end or engine behaviour. Not collected by CI (the leading underscore);
run it by path:

  npm run build   # the engine bundle (dist/main.js)
  cd frontend && HOLD_SEED=1 HOLD_MAX_MSGS=4000 HOLD_OUT_DIR=/tmp/hold-season python -m pytest tests/_hold_season.py -x -q --timeout=0 -p no:cacheprovider
  python scripts/hold_report.py --log /tmp/hold-season/fe-1.log --db /tmp/hold-season/app-1.db --line

The player's policy is what the numbers measure: by day, one talk budget per held phase (lognormal, median about 15, capped at 50, the real-play sample the report's bound was set from) and then the one-call
wait (ORW-1054: `hangOut` with `untilEvent`); in the evening 3-6 messages, then one wait and a turn-in, with no messages through the night; a line when the event is due; every card answered. The season stops
when the player leaves the house (the spectator regime is a different policy and is not played). Lines are numbered, so the report's repeated-line check has nothing to find here. Roles only.
HOLD_JUROR=1 keeps playing after the player leaves the house (a juror, or a watcher): the same policy, the player's own evening/night calls, and `trace-<seed>.txt` gets one line per loop pass once the player has left (week, phase, game clock, schedule, pending, the hang-out steer count) so a long hold can be read message by message (ORW-1788).
Env: HOLD_SEED (the season), HOLD_MAX_MSGS (cap on player messages), HOLD_OUT_DIR (where `fe-<seed>.log` and `app-<seed>.db` go).
"""
from __future__ import annotations

import json
import os
import random
import shutil
import time

import pytest

from test_m0_3_midgen_join import STUB, _stack  # noqa: F401
from test_p0h_day1_clock_e2e import _engine, _schedule, _send, _session, _start_day
from test_a40_due_ceremony_real_loop import _fresh
from _a64_walk import _decide
from _ws_turn_driver import season_scope

pytestmark = pytest.mark.browser


def _draw(rng: random.Random) -> int:
    return max(3, min(50, int(rng.lognormvariate(2.75, 0.5))))  # median ~15.6, p99 ~50


def test_one_season(_stack):  # collected only when named by path
    seed = int(os.environ.get("HOLD_SEED", "1"))
    cap = int(os.environ.get("HOLD_MAX_MSGS", "3000"))
    outdir = os.environ.get("HOLD_OUT_DIR", "/tmp/hold-orw1054")
    os.makedirs(outdir, exist_ok=True)
    rng = random.Random(seed)
    STUB.script.clear()
    season_scope(f"hold-{seed}")
    _fresh(_stack, seed)
    sid = _session(_stack, f"hold-{seed}")
    t0 = time.time()
    _start_day(_stack, sid, quick=False)
    n, waits, talk_left = 0, 0, _draw(rng)
    seen_sig, evening_left, pend_sig, pend_run = None, None, None, 0
    prog = open(os.path.join(outdir, f"progress-{seed}.txt"), "w")
    trace = open(os.path.join(outdir, f"trace-{seed}.txt"), "w") if os.environ.get("HOLD_JUROR") else None  # only a juror run has a trace
    fe_pos, steers = 0, 0  # the FE log is read from where the last pass stopped
    try:
        while n < cap:
            s, st = _schedule(_stack)
            if st.get("finished"):
                break
            left = (st.get("player") or {}).get("status") not in (None, "active")
            if left and not os.environ.get("HOLD_JUROR"):
                break  # the player has left the house: the in-house weeks are done (the spectator regime is not measured)
            if left and trace is not None:
                try:  # count the new hang-out steer lines since the last pass (-1 when the log cannot be read, so a failed read never looks like zero)
                    with open(_stack["fe_log"], "rb") as _f:
                        _f.seek(fe_pos)
                        _chunk = _f.read()
                        fe_pos += len(_chunk)
                    steers += _chunk.count(b"_hang_out_steer")
                    _ho = steers
                except OSError:
                    _ho = -1
                trace.write(f"{n} wk{st.get('week')} {str(st.get('phase')).lower()} {st.get('timeOfDay')} clock={st.get('clockLabel')} next={(s or {}).get('next')} due={(s or {}).get('due')} mins={(s or {}).get('minutesUntil')} tmrw={(s or {}).get('tomorrow')} pend={(st.get('pending') or {}).get('kind')} hangout_steers={_ho}\n")
                trace.flush()  # the state read at the top of this pass, before this pass's message
            pend = st.get("pending")
            if pend:
                psig = json.dumps(pend, sort_keys=True, default=str)
                pend_run = pend_run + 1 if psig == pend_sig else 1
                pend_sig = psig
                assert pend_run <= 50, f"a pending card was answered {pend_run} times and is still open: {str(pend.get('kind'))}"  # an unresolved card must fail the run, not spin it
                _decide(_stack, pend)
                continue
            pend_sig, pend_run = None, 0
            if st.get("timeOfDay") in ("night", "late-night"):
                evening_left = None
                _engine(_stack, "turnIn")
                _send(_stack, sid, f"Good morning {n}.", f"h-wake-{n}")
                n += 1
                continue
            sig = (st.get("week"), str(st.get("phase")).lower())
            if sig != seen_sig:
                seen_sig, talk_left, evening_left = sig, _draw(rng), None  # one talk budget per held phase (the real sample's unit), spent before the waits
            if isinstance(s, dict) and not s.get("due"):
                if talk_left > 0:
                    talk_left -= 1
                    _send(_stack, sid, f"Plain chat line {n}.", f"h-{n}")
                    n += 1
                elif st.get("timeOfDay") in ("evening", "night", "late-night"):
                    # the real-sample evening: a few messages, then ONE wait (no still-up messages through the night); the engine passes the night, the first line of the morning is the wake
                    if evening_left is None:
                        evening_left = rng.randint(3, 6)
                    if evening_left > 0:
                        evening_left -= 1
                        _send(_stack, sid, f"Plain chat line {n}.", f"h-{n}")
                        n += 1
                    else:
                        evening_left = None
                        _send(_stack, sid, "I'll wait around for the ceremony.", f"h-w-{n}")
                        n += 1
                        waits += 1
                        r = _engine(_stack, "turnIn")
                        if not (isinstance(r, dict) and r.get("held")):
                            _send(_stack, sid, f"Good morning {n}.", f"h-wake-{n}")
                            n += 1
                else:
                    kind = "competition" if "competition" in str(s.get("next") or "") else "ceremony"
                    _send(_stack, sid, f"I'll wait around for the {kind}.", f"h-w-{n}")
                    n += 1
                    waits += 1
                continue
            # due (or no schedule): one line lets production call it
            _send(_stack, sid, f"Ready {n}.", f"h-due-{n}")
            n += 1
            if n % 25 == 0:
                prog.write(f"{n} msgs, {waits} waits, week {st.get('week')} phase {st.get('phase')}, {int(time.time()-t0)}s\n"); prog.flush()
    finally:  # written even when the run dies, so the report can still read what was played
        prog.write(f"END {n} msgs, {waits} waits, finished={bool(_schedule(_stack)[1].get('finished'))}, {int(time.time()-t0)}s\n"); prog.close()
        if trace is not None:
            trace.close()
        shutil.copy(_stack["fe_log"], os.path.join(outdir, f"fe-{seed}.log"))
        import sqlite3  # the live db is WAL: a file copy would miss the uncheckpointed rows, the backup API reads them
        src = sqlite3.connect(f"file:{_stack['fe_db']}?mode=ro", uri=True); dst = sqlite3.connect(os.path.join(outdir, f"app-{seed}.db")); src.backup(dst); dst.close(); src.close()

#!/usr/bin/env python3
"""ORW-109: the veto-ceremony and finale beats of the formal short tier (`live_short.py --veto-ceremony` / `--finale`; `--eviction` is eviction_e1.py).

Each beat JUMPS the engine to its phase with the engine's own closed-set player API (the simplest legal answers, stopping AT the phase and never past it, no model
call), then plays a few real chat turns on the real narrator under the run's budget. Nothing here starts a service or spends on its own. Roles only.
The pure helpers are unit-tested offline in frontend/tests/test_live_compare.py.
"""
from __future__ import annotations

VETO_LINES = [
    "I wait for the Veto Ceremony. Let's do it now.",
    "I watch the veto holder and listen to what they decide.",
    "I look around the room to see who is nervous.",
    "I stay close and wait for the veto holder to announce it.",
]
FINALE_LINES = [
    "I take a breath and listen to the finalists' statements.",
    "I listen to the jurors' questions.",
    "I watch the votes being read.",
    "I wait for the winner to be announced.",
]
MAX_BEAT_TURNS = 6
# ORW-1753: the finale is ONE beat per advanceGame (~30 beats, ~29 game minutes each), so four chat lines never reach the winner. Play until the engine says the season is over,
# capped at 40 chat turns: at ~15-20 s a turn that is ~10-14 minutes of the 40-minute wall limit (live_short ORW-1742), with room for the earlier beats, and a turn can play more than
# one beat, so 40 covers the ~30. The in-harness --max-spend / --max-turns caps still stop a run first (a clean CAPPED report).
FINALE_MAX_TURNS = 40
# ORW-1741: the closed-set walk from the Week-1 eviction to the finale. A stub-engine season (seed 7, the run's flags all on) took 450 steps over 14 more weeks,
# 25-37 a week; the old 400 ran out at the Week-14 eviction, exactly where the live run stopped. 16 houseguests can take up to 16 weeks (a battle-back adds one),
# so 16 weeks x 40 steps = 640, with headroom: 800. A real engine stall still ends the walk early (live_short.WALK_STALL_STEPS), so the headroom costs nothing then.
FINALE_MAX_STEPS = 800


def bounded(n, default=4, ceiling=MAX_BEAT_TURNS):
    try:
        n = int(n)
    except (TypeError, ValueError):
        return default
    return max(1, min(ceiling, n))


def beat_lines(lines, n):
    return [lines[min(i, len(lines) - 1)] for i in range(bounded(n))]


def finale_lines(n):
    """ORW-1753: n finale chat lines, cycling the four so no two neighbours repeat (the livelock rule reads the same reply three times running)."""
    return [FINALE_LINES[i % len(FINALE_LINES)] for i in range(max(1, int(n)))]


def veto_ceremony_fired(state, phase_at_start="veto-ceremony"):
    """True once the engine committed the ceremony: the phase moved on from the veto ceremony."""
    return (state or {}).get("phase") != phase_at_start


def finale_over(state):
    s = state or {}
    return bool(s.get("finished")) or bool(s.get("winner")) or s.get("phase") == "complete"


def walk_verdict(walk, reached):
    """ORW-1741: why the closed-set walk ended, so a miss says whether the harness's step budget ran out or the engine stopped moving."""
    w = walk or {}
    steps, cap, longest = w.get("steps"), w.get("max_steps"), w.get("longest")
    if reached:
        return f"walk reached it in {steps} of {cap} steps"
    if w.get("stalled"):
        return f"walk verdict: ENGINE STALL, the phase did not move for {longest} steps (after {steps} of {cap})"
    if steps is not None and cap is not None and steps >= cap:
        return f"walk verdict: STEP BUDGET SPENT, {steps} of {cap} steps used while the season was still moving (longest phase {longest} steps)"
    return f"walk verdict: unknown, {steps} of {cap} steps"


def run_veto_ceremony(eng, play, check, chat, turns=4):
    """Jump to the veto ceremony and play it through the real chat. V1 reached, V2 the ceremony fires inside the stall window (the ORW-10 shape: the ceremony is due and the
    narration never commits it)."""
    from eviction_e1 import advance_to_due
    from live_week import CARD, Week
    eng.play_pendings_until("veto-ceremony", "v1", max_steps=80)
    st = eng.call("getGameState")
    reached = st.get("phase") == "veto-ceremony"
    check("V1-reached-veto-ceremony", reached, f"phase {st.get('phase')} week {st.get('week')} (forced entry: the engine's closed set, stopped at the veto ceremony)")
    if not reached:
        return
    eng.jumps += 1   # the runner's own clock moves are tagged so K1 never blames the game for them
    advance_to_due(eng, minutes_before=0)
    ds = (eng.call("getGameState") or {}).get("daySchedule") or {}
    # the stall rule judges an event that is DUE: a ceremony still minutes away is not a stall (the first run of this beat read 20 minutes and called it one)
    check("V1b-ceremony-is-due", bool(ds.get("due")), f"daySchedule due={ds.get('due')} minutesUntil={ds.get('minutesUntil')} before the first chat turn (moved by engine ticks)")
    if not ds.get("due"):
        return
    week = Week(chat.page, chat.base)
    week.name_fn = lambda: ((eng.call("getGameState") or {}).get("player") or {}).get("name")
    fired, played = False, 0
    for line in beat_lines(VETO_LINES, turns):
        if chat.page.evaluate(CARD):
            week.card_turn()
        play(f"veto-ceremony-{played + 1}", line); played += 1
        if veto_ceremony_fired(eng.call("getGameState")):
            fired = True
            break
    check("V2-veto-ceremony-fires", fired, f"{played} chat turn(s) with the ceremony due; fired={fired} (the stall rule allows 3 turns, 1 after an explicit ask)")


def run_finale(eng, play, check, chat, turns=FINALE_MAX_TURNS):
    """Jump to the finale and play it through the real chat. F1 reached, F2 the finale played to the engine's own end (`finale_over`) or hit the turn cap, said plainly (never a phantom winner: B5 reads every turn)."""
    from live_week import CARD, Week
    eng.jumps += 1   # the whole closed-set walk to the finale is the runner's own move (tagged so K1 never blames the game)
    from live_short import WALK_STALL_STEPS
    eng.play_pendings_until("finale", "f1", max_steps=FINALE_MAX_STEPS, stall_steps=WALK_STALL_STEPS)
    st = eng.call("getGameState")
    reached = st.get("phase") in ("finale", "complete") or finale_over(st)
    check("F1-reached-finale", reached, f"phase {st.get('phase')} week {st.get('week')} (forced entry: the engine's closed set, stopped at the finale); {walk_verdict(getattr(eng, 'walk', None), reached)}")
    if not reached:
        return
    week = Week(chat.page, chat.base)
    week.name_fn = lambda: ((eng.call("getGameState") or {}).get("player") or {}).get("name")
    played = 0
    over = finale_over(st)
    for line in finale_lines(turns):
        if chat.page.evaluate(CARD):
            week.card_turn()
        play(f"finale-{played + 1}", line); played += 1
        over = finale_over(eng.call("getGameState"))
        if over:
            break
    st = eng.call("getGameState")
    end = "the season finished (the engine recorded the winner)" if over else f"the cap of {turns} chat turn(s) was hit with the season NOT finished"
    check("F2-finale-engine-consistent", bool(st.get("phase")), f"phase {st.get('phase')} finished={st.get('finished')} after {played} chat turn(s): {end}; a winner named in narration before the engine recorded one fails B5", "note")

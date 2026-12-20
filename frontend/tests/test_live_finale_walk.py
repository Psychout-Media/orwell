"""ORW-1741: the live short tier's closed-set walk to the finale (scripts/live-run/beats.py run_finale over live_short.Engine.play_pendings_until).

A live run stopped at the Week-14 eviction with F1 'stopped at the finale': the walk's 400-step budget ran out (a stub-engine season took 450 steps from the
Week-1 eviction, 25-37 a week). These drive the REAL walk against a fake engine that plays a season one step per advance: a full season reaches the finale inside
the budget, the old budget does not and says so, and an engine stuck in one phase is named a stall instead of a spent budget. No browser, no narrator, no rig."""
import importlib.util
import pathlib
import sys

LIVE = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "live-run"
sys.path.insert(0, str(LIVE))
_spec = importlib.util.spec_from_file_location("live_short", LIVE / "live_short.py")
ls = importlib.util.module_from_spec(_spec)
sys.modules.setdefault("live_short", ls)
_spec.loader.exec_module(ls)
_bs = importlib.util.spec_from_file_location("beats", LIVE / "beats.py")
beats = importlib.util.module_from_spec(_bs)
_bs.loader.exec_module(beats)

PHASES = ["hoh-competition", "nominations", "veto-competition", "veto-ceremony", "eviction"]


class SeasonEngine(ls.Engine):
    """A season that moves one step per advance: `per_phase` advances in each phase, weeks up to `weeks`, then the finale. `stuck_at` freezes it at a (week, phase)."""

    def __init__(self, weeks=15, per_phase=7, start_week=1, start_phase="eviction", stuck_at=None):
        super().__init__("http://fake", "t")
        self.weeks, self.per_phase, self.stuck_at = weeks, per_phase, stuck_at
        self.week, self.idx, self.n = start_week, PHASES.index(start_phase), 0
        self.advances = 0

    def phase(self):
        return "finale" if self.week > self.weeks else PHASES[self.idx]

    def call(self, name, args=None):
        if name == "getGameState":
            return {"phase": self.phase(), "week": self.week, "clockLabel": "2:00pm, Day 9", "finished": False}
        if name == "advanceGame":
            self.advances += 1
            if self.phase() != "finale" and (self.week, self.phase()) != self.stuck_at:
                self.n += 1
                if self.n >= self.per_phase:
                    self.n, self.idx = 0, self.idx + 1
                    if self.idx == len(PHASES):
                        self.idx, self.week = 0, self.week + 1
            return {"event": {"beat": self.phase()}}
        return {}


def _steps_from_week1_eviction(eng):
    return (eng.weeks - eng.week) * len(PHASES) * eng.per_phase + (len(PHASES) - eng.idx) * eng.per_phase


def test_a_full_season_reaches_the_finale_inside_the_walk_budget():
    eng = SeasonEngine(weeks=15, per_phase=7)   # 35 steps a week from the Week-1 eviction: about the measured season (450 steps, 25-37 a week)
    need = _steps_from_week1_eviction(eng)
    assert 400 < need <= beats.FINALE_MAX_STEPS
    assert eng.play_pendings_until("finale", "f1", max_steps=beats.FINALE_MAX_STEPS, stall_steps=ls.WALK_STALL_STEPS)
    assert eng.walk["reached"] and eng.walk["steps"] == need and not eng.walk["stalled"]
    assert eng.walk["longest"] <= eng.per_phase


def test_the_budget_covers_the_longest_season_at_the_worst_measured_weekly_cost():
    eng = SeasonEngine(weeks=16, per_phase=8)   # 16 weeks (a battle-back's extra week) at 40 a week
    assert eng.play_pendings_until("finale", "f1", max_steps=beats.FINALE_MAX_STEPS, stall_steps=ls.WALK_STALL_STEPS)


def test_a_season_longer_than_the_budget_is_named_a_spent_budget_not_a_stop():
    eng = SeasonEngine(weeks=15, per_phase=7)
    assert not eng.play_pendings_until("finale", "f1", max_steps=400, stall_steps=ls.WALK_STALL_STEPS)   # the old budget stops short in a late week, like the live run
    assert eng.walk["at"]["phase"] != "finale" and eng.walk["at"]["week"] >= 12 and not eng.walk["stalled"] and eng.walk["steps"] == 400
    v = beats.walk_verdict(eng.walk, False)
    assert v.startswith("walk verdict: STEP BUDGET SPENT") and "400 of 400" in v


def test_an_engine_stuck_in_one_phase_is_named_a_stall_and_ends_the_walk_early():
    eng = SeasonEngine(weeks=15, per_phase=7, stuck_at=(14, "eviction"))
    assert not eng.play_pendings_until("finale", "f1", max_steps=beats.FINALE_MAX_STEPS, stall_steps=ls.WALK_STALL_STEPS)
    assert eng.walk["stalled"] and eng.walk["at"] == {"week": 14, "phase": "eviction"} and eng.walk["steps"] < beats.FINALE_MAX_STEPS
    assert beats.walk_verdict(eng.walk, False).startswith("walk verdict: ENGINE STALL")


def test_the_other_walks_keep_their_old_behaviour_without_a_stall_limit():
    eng = SeasonEngine(weeks=15, per_phase=7, stuck_at=(1, "eviction"))
    assert not eng.play_pendings_until("finale", "e1", max_steps=80)
    assert not eng.walk["stalled"] and eng.walk["steps"] == 80


class _Chat:
    page, base = None, "http://x"


def test_f1_names_the_walks_verdict():
    eng, got = SeasonEngine(weeks=15, per_phase=7, stuck_at=(14, "eviction")), []
    beats.run_finale(eng, lambda *a: None, lambda cid, ok, d, sev="fail": got.append((cid, ok, d)), _Chat())
    assert got == [("F1-reached-finale", False, got[0][2])] and "ENGINE STALL" in got[0][2] and "week 14" in got[0][2]

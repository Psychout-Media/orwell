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


# --- ORW-1753: the finale is played to its end, and a healthy finale is never a stall ---------------------------------------------------------------------
import live_compare as _lc  # noqa: E402


def _fin(i, clock_pre, clock, phase="finale", pending=False):
    return {"label": f"finale-{i}", "msg": "I listen.", "text": f"beat {i}", "phase": phase, "phase_before": "finale", "clock_pre_send": clock_pre, "clock": clock,
            "ds": {"due": True, "next": "finale"}, "engine_pending": pending, "harness_jump": 0}


def test_four_finale_turns_that_move_the_clock_are_not_a_stall():
    turns = [_fin(1, "6:00pm, Day 9", "6:29pm, Day 9"), _fin(2, "6:29pm, Day 9", "6:58pm, Day 9"),
             _fin(3, "6:58pm, Day 9", "7:27pm, Day 9"), _fin(4, "7:27pm, Day 9", "7:56pm, Day 9")]
    assert _lc.detect_stall(turns) == []


def test_a_finale_that_moves_neither_clock_nor_phase_is_still_a_stall():
    turns = [_fin(i, "6:00pm, Day 9", "6:00pm, Day 9") for i in range(1, 5)]
    assert [f["id"] for f in _lc.detect_stall(turns)] == ["S1-stall[finale-4]"]


def test_a_message_tick_does_not_excuse_a_stall_outside_the_finale():
    turns = [dict(_fin(i, "6:00pm, Day 9", "6:05pm, Day 9", phase="veto-ceremony"), phase_before="veto-ceremony", ds={"due": True, "next": "veto-ceremony"}) for i in range(1, 5)]
    assert _lc.detect_stall(turns)


def test_b5_catches_a_winner_announced_mid_finale_before_the_engine_has_one():
    cast = ["Aa Bb", "Cc Dd"]
    for text in ("Aa Bb wins the season!", "And the winner is Aa Bb.", "Aa Bb is the winner of the whole game."):
        t = {"label": "f", "text": text, "phase": "finale", "phase_before": "finale", "cast": cast, "finished": False, "winner": None}
        assert any(c["id"].startswith("B5-winner") and not c["ok"] for c in _lc.compare_turn(t)), text


class FinaleEngine(ls.Engine):
    """The finale state as the engine serves it: finished once `finish_at` chat turns were played (None = never)."""

    def __init__(self, finish_at=None):
        super().__init__("http://fake", "t")
        self.finish_at, self.turns = finish_at, 0

    def play_pendings_until(self, *a, **k):
        pass

    def call(self, name, args=None):
        if name == "getGameState":
            done = self.finish_at is not None and self.turns >= self.finish_at
            return {"phase": "complete" if done else "finale", "finished": done, "winner": "x" if done else None}
        return {}


class _Page:
    def evaluate(self, *_):
        return False


class _Chat:
    page, base = _Page(), "http://fake"


def _play_finale(eng, turns=beats.FINALE_MAX_TURNS):
    lines, checks = [], []

    def play(label, line):
        eng.turns += 1; lines.append(line)

    beats.run_finale(eng, play, lambda i, ok, d, sev="fail": checks.append((i, ok, d)), _Chat(), turns)
    return lines, checks


def test_run_finale_plays_until_the_engine_says_the_season_is_over():
    lines, checks = _play_finale(FinaleEngine(finish_at=9))
    assert len(lines) == 9 and all(a != b for a, b in zip(lines, lines[1:]))
    assert "the season finished" in dict((i, d) for i, _, d in checks)["F2-finale-engine-consistent"]


def test_run_finale_stops_at_the_cap_and_says_the_season_did_not_finish():
    lines, checks = _play_finale(FinaleEngine(finish_at=None), turns=12)
    assert len(lines) == 12
    detail = dict((i, d) for i, _, d in checks)["F2-finale-engine-consistent"]
    assert "cap of 12" in detail and "NOT finished" in detail


# --- ORW-1755: the finale's own progress is the commit signal, so a run of 5-minute vote-reveal beats is not a stall ------------------------------------
def _rev(i, n):
    t = _fin(i, f"9:{i:02d}pm, Day 9", f"9:{i + 5:02d}pm, Day 9")
    t.update(finale_sig_pre=["reveal", n, None, False], finale_sig=["reveal", n + 1, None, False])
    return t


def test_reveal_beats_that_move_only_the_message_tick_are_not_a_stall_when_the_finale_progress_moves():
    assert _lc.detect_stall([_rev(i, i) for i in range(10, 16)]) == []


def test_reveal_beats_with_an_unmoved_finale_signal_and_a_tick_clock_are_still_a_stall():
    turns = [dict(_rev(i, 3), finale_sig=["reveal", 3, None, False]) for i in range(10, 15)]
    assert [f["id"] for f in _lc.detect_stall(turns)] == ["S1-stall[finale-13]"]


def test_the_signal_is_a_fingerprint_with_no_name_in_it():
    import live_short as _ls
    sig = _ls.finale_sig({"stage": "questions", "reveals": [1, 2], "asking": {"name": "Aa Bb"}, "winner": None})
    assert sig[:2] == ["questions", 2] and "Aa" not in str(sig) and _ls.finale_sig(None) is None

"""ORW-1745: K1 (no skipped time) on the live short tier's finale turn.

A confirm run failed K1 on its first finale turn with "clock 136.5h -> 1605.1h (+2.1h)". The closed-set walk to the finale (Week 1 -> Week 14) is the runner's own move;
K1 already judged only the message's own share (the clock read just before the send), but its detail printed the clock from before the walk, and the +2.1h was the
engine's finale budget (about 2h, the finale resolved inside the reply), which the pass bar calls a ceremony, not skipped time.

These drive the REAL walk (beats.run_finale over live_short.Engine.play_pendings_until) and the REAL turn reads (live_short.engine_reads) against a fake engine whose clock
jumps during the walk and moves by a chosen amount inside the chat turn. No browser, no narrator, no rig. Roles only."""
import importlib.util
import pathlib
import sys

LIVE = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "live-run"
sys.path.insert(0, str(LIVE))
_spec = importlib.util.spec_from_file_location("live_short", LIVE / "live_short.py")
ls = importlib.util.module_from_spec(_spec)
sys.modules.setdefault("live_short", ls)
_spec.loader.exec_module(ls)
ls = sys.modules["live_short"]
_bs = importlib.util.spec_from_file_location("beats", LIVE / "beats.py")
beats = importlib.util.module_from_spec(_bs)
_bs.loader.exec_module(beats)


def _label(hours):
    """The engine's clock label for an absolute hour count (abs_hours' inverse, daytime only)."""
    day, h = int(hours // 24) + 1, hours % 24
    hh, mm = int(h), int(round((h - int(h)) * 60))
    return f"{(hh - 1) % 12 + 1}:{mm:02d}{'am' if hh < 12 else 'pm'}, Day {day}"


class FinaleEngine(ls.Engine):
    """The Week-1 eviction evening; the walk (`walk_steps` advances) lands the finale at 7:00pm Day 67. A chat turn moves the clock by `turn_hours` and, when
    `resolves`, finishes the season (the engine's finale advanced inside the turn)."""

    def __init__(self, turn_hours, resolves, walk_steps=12, start=136.5, finale_at=1603.0):
        super().__init__("http://fake", "t")
        self.hours, self.phase, self.finished = start, "eviction", False
        self.walk_left, self.finale_at = walk_steps, finale_at
        self.turn_hours, self.resolves = turn_hours, resolves

    def call(self, name, args=None, timeout=90):
        if name == "getGameState":
            return {"phase": self.phase, "week": 14 if self.phase == "finale" else 1, "clockLabel": _label(self.hours), "finished": self.finished, "winner": "w" if self.finished else None}
        if name == "advanceGame":
            self.walk_left -= 1
            if self.walk_left <= 0:
                self.phase, self.hours = "finale", self.finale_at
            else:
                self.hours += (self.finale_at - self.hours) / 2
            return {"event": {"beat": self.phase}}
        return {}

    def chat_turn(self):
        self.hours += self.turn_hours
        if self.resolves:
            self.finished = True


class _Page:
    def evaluate(self, js):
        return None   # no decision card on screen


class _Chat:
    page, base = _Page(), "http://fake"


def _run(eng, prior=None):
    """A prior turn at the Week-1 eviction evening, then run_finale; returns the K1/K2 checks."""
    turns, checks = [], []

    def check(cid, ok, detail, severity="fail"):
        checks.append({"id": cid, "ok": bool(ok), "severity": severity, "detail": detail})

    def play(label, text, expect_phase=None):
        st0 = eng.call("getGameState")
        eng.chat_turn()
        st = eng.call("getGameState")
        t = {"label": label, "msg": text[:80], "secs": 6, "ds": None, "text": "The finalists speak in turn. " * 10, "settled": True, "timed_out": False, "new_bubbles": 1}
        t.update(ls.engine_reads(eng, st0, st))
        turns.append(t)
        return t

    turns.append(prior or {"label": "eviction-1", "msg": "x", "secs": 6, "phase": "eviction", "phase_before": "eviction", "clock": _label(eng.hours), "ds": None,
                            "text": "x" * 220, "settled": True, "timed_out": False, "new_bubbles": 1, "harness_jump": 0, "clock_pre_send": None})
    beats.run_finale(eng, play, check, _Chat(), turns=1)
    sc = []
    ls.score(turns, sc, lambda cid, ok, detail, severity="fail": sc.append({"id": cid, "ok": bool(ok), "severity": severity, "detail": detail}), 300)
    return turns, [c for c in sc if c["id"].startswith(("K1", "K2"))]


def _fails(k):
    return [c for c in k if not c["ok"] and c["severity"] == "fail"]


def test_the_walk_jump_plus_the_finale_resolving_in_the_turn_is_no_k1_finding():
    turns, k = _run(FinaleEngine(turn_hours=2.1, resolves=True))
    assert turns[-1]["clock_pre_send"] == "7:00pm, Day 67"   # the before-read is taken after the walk, right before the send
    assert not _fails(k), _fails(k)
    assert [c for c in k if c["id"] == "K1-clock-jump-ceremony[finale-1]" and c["severity"] == "note"]


def test_a_finale_turn_that_moves_little_is_only_the_runner_note():
    _, k = _run(FinaleEngine(turn_hours=0.5, resolves=False))
    assert not _fails(k)
    assert [c for c in k if c["id"].startswith("K1-clock-jump-by-runner[finale-1]")]


def test_eighteen_hours_inside_the_finale_turn_is_still_skipped_time_even_if_the_season_ended():
    _, k = _run(FinaleEngine(turn_hours=18.0, resolves=True))
    f = _fails(k)
    assert [c for c in f if c["id"] == "K1-no-skipped-time[finale-1]"]
    assert "1603.0h -> 1621.0h (+18.0h)" in f[0]["detail"]   # judged from the clock right before the send, and the detail says so (not the clock before the walk)


def test_two_hours_in_a_finale_turn_with_no_finale_advance_is_skipped_time():
    _, k = _run(FinaleEngine(turn_hours=2.1, resolves=False))
    f = _fails(k)
    assert [c for c in f if c["id"] == "K1-no-skipped-time[finale-1]"]
    assert "1603.0h -> 1605.1h (+2.1h)" in f[0]["detail"]


def test_the_finale_allowance_is_the_finale_budget_not_any_jump():
    _, k = _run(FinaleEngine(turn_hours=3.0, resolves=True))
    assert [c for c in _fails(k) if c["id"] == "K1-no-skipped-time[finale-1]"]


def _beat_turn(label, phase_before, phase, pre, after, jumps):
    return {"label": label, "msg": "I wait for the ceremony.", "secs": 6, "phase": phase, "phase_before": phase_before, "clock": after, "clock_pre_send": pre, "harness_jump": jumps,
            "ds": None, "text": "You wait in the living room. " * 10, "settled": True, "timed_out": False, "new_bubbles": 1}


def _score(turns):
    sc = []
    ls.score(turns, sc, lambda cid, ok, detail, severity="fail": sc.append({"id": cid, "ok": bool(ok), "severity": severity, "detail": detail}), 300)
    return [c for c in sc if c["id"].startswith("K1") and not c["ok"] and c["severity"] == "fail"]


def test_the_veto_ceremony_and_eviction_jumps_judge_the_message_from_the_pre_send_clock():
    """The same read pattern at the other forced beats: the runner's move is excused, the message's own share is judged and reported from the pre-send clock."""
    prev = _beat_turn("veto-morning-4", "veto-competition", "veto-competition", "8:51am, Day 4", "8:56am, Day 4", 0)
    ok_veto = _beat_turn("veto-ceremony-1", "veto-ceremony", "veto-ceremony", "4:00pm, Day 5", "4:35pm, Day 5", 3)
    assert not _score([prev, ok_veto])
    bad_veto = _beat_turn("veto-ceremony-1", "veto-ceremony", "veto-ceremony", "4:00pm, Day 5", "6:30pm, Day 5", 3)
    f = _score([prev, bad_veto])
    assert f and "112.0h -> 114.5h (+2.5h)" in f[0]["detail"]
    ok_evict = _beat_turn("eviction-1", "eviction", "eviction", "4:00pm, Day 6", "4:29pm, Day 6", 1)
    assert not _score([prev, ok_evict])
    bad_evict = _beat_turn("eviction-1", "eviction", "eviction", "4:00pm, Day 6", "7:00pm, Day 6", 1)
    f = _score([prev, bad_evict])
    assert f and "136.0h -> 139.0h (+3.0h)" in f[0]["detail"]

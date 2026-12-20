"""ORW-1739: the runner finishes a production-paced premiere before T12 reads it.

Since ORW-1524 a played premiere runs on production timing: one arrival every 10 game minutes, the champagne circle 30 minutes after the last, and an advance
never brings either early (it answers `held`; tests/realpath/premiereProductionOrder1524.test.ts). Two real-narrator short runs ended the mingle at 16 of 16
(circle due 10 minutes later) and at 12 of 16; the runner's `entrances()` then asked `advanceGame` 80 times at the same game minute, every answer `held`, and
T12 read stage 'entrances'. The fake below keeps that schedule; roles only, no names.
"""
import importlib.util, pathlib
spec = importlib.util.spec_from_file_location("live_short", pathlib.Path(__file__).parent / "live_short.py")
ls = importlib.util.module_from_spec(spec); spec.loader.exec_module(ls)

ARRIVAL_EVERY, CIRCLE_AFTER_LAST, PER_MESSAGE, TOTAL, TOAST_BATCHES = 10, 30, 5, 16, 4


class PacedEngine(ls.Engine):
    """The engine's premiere as production runs it: minutes move only on a message tick; due beats release on a tick or an advance; the toast then runs one batch per advance."""

    def __init__(self, inside, minutes_to_next, circle_ever=True):
        super().__init__("http://engine.invalid", "t")
        self.minute, self.inside, self.stage, self.batches = 0, inside, "entrances", 0
        self.next_at, self.circle_ever, self.asks = minutes_to_next, circle_ever, 0

    def _release_due(self):
        while self.stage == "entrances" and self.minute >= self.next_at:
            if self.inside >= TOTAL:
                if not self.circle_ever: return  # the product bug the check must still catch: the circle is never called
                self.stage = "toast"; return
            self.inside += 1
            self.next_at += CIRCLE_AFTER_LAST if self.inside >= TOTAL else ARRIVAL_EVERY

    def call(self, name, args=None):
        if name == "premiereIntros":
            e = {"stage": self.stage, "insideCount": self.inside, "total": TOTAL}
            if self.stage == "toast" and self.batches: e["toastRemaining"] = TOTAL - 4 * self.batches
            return {"entrance": e}
        if name == "noteMessage":
            self.minute += PER_MESSAGE; self._release_due(); return {}
        if name == "advanceGame":
            self.asks += 1
            if self.stage == "entrances":
                before = (self.stage, self.inside); self._release_due()
                if (self.stage, self.inside) == before:
                    return {"held": {"next": "champagne-circle" if self.inside >= TOTAL else "premiere-arrival", "minutesUntil": max(0, self.next_at - self.minute), "reason": "schedule"}}
                return {"event": {"beat": "premiere-entrance"}}
            if self.stage == "toast":
                self.batches += 1
                if self.batches >= TOAST_BATCHES: self.stage = "done"
                return {"event": {"beat": "premiere-toast"}}
            return {}
        raise AssertionError(f"unexpected engine call {name}")


def _end(eng):
    eng.entrances()
    return (eng.call("premiereIntros") or {}).get("entrance") or {}


def test_everyone_in_and_the_circle_not_due_yet_is_waited_for_then_every_toast_is_read():
    eng = PacedEngine(inside=16, minutes_to_next=20)  # the first run: all 16 inside, the circle 20 minutes off
    ent = _end(eng)
    ok, detail = ls.premiere_toast_check(ent)
    assert ok, detail
    assert eng.minute >= 20 and ent["stage"] == "done"


def test_arrivals_still_due_are_waited_for_too():
    eng = PacedEngine(inside=12, minutes_to_next=5)  # the second run: 12 of 16 inside when the mingle ended
    ent = _end(eng)
    assert ls.premiere_toast_check(ent)[0]
    assert ent["insideCount"] == ent["total"] == 16


def test_a_circle_that_is_never_called_still_fails_t12_and_the_wait_is_bounded():
    eng = PacedEngine(inside=16, minutes_to_next=20, circle_ever=False)
    ent = _end(eng)
    ok, detail = ls.premiere_toast_check(ent)
    assert not ok and "'entrances'" in detail and "None" in detail
    assert eng.asks <= 240


def test_a_toast_left_over_fails_t12():
    assert not ls.premiere_toast_check({"stage": "toast", "toastRemaining": 3})[0]
    assert ls.premiere_toast_check({"stage": "done", "toastRemaining": 0})[0]
    assert ls.premiere_toast_check({})[0]  # no staged premiere at all (a non-played game)


def test_the_old_runner_left_the_stage_at_entrances():
    """The failing-first proof: asking `advanceGame` alone at one game minute never reaches the circle."""
    eng = PacedEngine(inside=16, minutes_to_next=20)
    for _ in range(80):
        if eng.call("advanceGame").get("pending"): break
    assert eng.call("premiereIntros")["entrance"]["stage"] == "entrances"

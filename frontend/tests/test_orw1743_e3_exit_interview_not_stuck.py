"""ORW-1743: the forced-eviction short tier's E3-no-stuck-card check (scripts/live-run/eviction_e1.py) against the voted-out player's own exit interview.

A confirm run failed E3 with "a card or pending is still open (pending 'exit-interview')" while all 14 ceremony cards were answered: the player was the one
voted out in Week 1, and the night's last step opened THEIR OWN exit interview (feature 0130: the engine never authors it; the game waits for the player's
answer, then the spectator choice). The check counted that card as stuck. These drive the REAL eviction_e1.run with the REAL live_week predicate over a
fake engine and page (no browser, no narrator, no rig): the player's own end-of-night card is the night's end; any other open card still fails, and the
same card while the player is still in the house still fails. Roles only."""
import importlib.util
import pathlib
import sys

LIVE = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "live-run"
sys.path.insert(0, str(LIVE))


def _load(name):
    if name in sys.modules and getattr(sys.modules[name], "__file__", None) == str(LIVE / f"{name}.py"):
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, LIVE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ls = _load("live_short")
lw = _load("live_week")
ev = _load("eviction_e1")

PLAYER = "Player Role"
OTHER = "Nominee Role"


class _Eng:
    """Eviction night of `steps` ceremony cards; the evictee is recorded after step `resolve_at`; then `end_pending` stays open (with its card on screen)."""

    def __init__(self, evictee, end_pending, steps=3, resolve_at=3):
        self.evictee, self.end_pending, self.steps, self.resolve_at, self.answered = evictee, end_pending, steps, resolve_at, 0

    def hour(self): return (16, 0)
    def play_pendings_until(self, phase, tag, max_steps=40): return True

    def pending(self):
        if self.answered < self.steps: return {"kind": "ceremony-step"}
        return self.end_pending

    def call(self, name, args=None):
        if name == "getGameState":
            return {"phase": "eviction", "week": 1, "clockLabel": "4:00pm, Day 6", "player": {"name": PLAYER},
                    "daySchedule": {"minutesUntil": 0, "due": True}, "pending": self.pending()}
        if name == "seasonRecap":
            return {"evicted": [{"name": self.evictee}] if self.answered >= self.resolve_at else []}
        return {}


def _run(monkeypatch, eng):
    class _W:
        def __init__(self, *a, **k): self.name_fn = None
        def card_turn(self): eng.answered += 1; return {"label_extra": "card"}

    class _P:
        def evaluate(self, js, *a): return {"title": "card", "opts": ["a"]} if eng.pending() else None

    class _C:
        page, base = _P(), "http://x"

    monkeypatch.setattr(lw, "Week", _W)
    checks = []
    ev.run(eng, lambda l, t: None, lambda cid, ok, d, sev="fail": checks.append((cid, ok, d)), _C(), 4)
    return {c[0]: (c[1], c[2]) for c in checks}


def test_the_voted_out_players_own_exit_interview_is_the_nights_end_not_a_stuck_card(monkeypatch):
    got = _run(monkeypatch, _Eng(PLAYER, {"kind": "exit-interview", "evictee": "player"}))
    assert got["E2-eviction-resolved"][0] is True
    ok, detail = got["E3-no-stuck-card"]
    assert ok is True and "exit-interview" in detail


def test_the_spectator_choice_after_it_is_the_nights_end_too(monkeypatch):
    assert _run(monkeypatch, _Eng(PLAYER, {"kind": "spectator-choice"}))["E3-no-stuck-card"][0] is True


def test_an_exit_interview_while_the_player_is_still_in_the_house_still_fails(monkeypatch):
    ok, detail = _run(monkeypatch, _Eng(OTHER, {"kind": "exit-interview"}))["E3-no-stuck-card"]
    assert ok is False and "exit-interview" in detail


def test_any_other_card_left_open_still_fails_even_when_the_player_is_out(monkeypatch):
    ok, detail = _run(monkeypatch, _Eng(PLAYER, {"kind": "ceremony-step"}, steps=99))["E3-no-stuck-card"]
    assert ok is False and "ceremony-step" in detail


def test_a_clean_night_end_passes(monkeypatch):
    ok, detail = _run(monkeypatch, _Eng(OTHER, None))["E3-no-stuck-card"]
    assert ok is True and "nothing pending" in detail


def test_the_predicate_is_the_live_week_one():
    """One rule for both stuck-card checks (W6 in live_week, E3 here): a non-end card or a player still in the house is always stuck."""
    assert not ev.night_card_is_stuck({"title": "x"}, {"kind": "exit-interview"}, True)
    assert ev.night_card_is_stuck({"title": "x"}, {"kind": "exit-interview"}, False)
    assert ev.night_card_is_stuck(None, {"kind": "goodbye-message"}, True)
    assert ev.night_card_is_stuck({"title": "x"}, None, True)
    assert not ev.night_card_is_stuck(None, None, False)

"""ORW-1306 (TC-4.7), one check S13, DARK: with the one check active, the setting `game_one_check_no_stitch` switches off the stitching and continuation paths so the check's rewrite (else the
plain line) is the only remedy. OFF by default, and inert unless the check is active. ORW-1302 (TC-4.2) criteria 1 to 3 are pinned by test_one_check_wired.py (S2). Roles and invented names only."""
import asyncio
import re
from pathlib import Path

import pytest

import src.agent_tools  # noqa: F401  (import order: agent_tools before routes.chat_helpers)
from test_one_check_wired import CALLS, _on  # noqa: F401
from test_one_check_wired_review import _drive2

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off"), pytest.mark.usefixtures("converted_rules_promoted")]

SRC = Path(__file__).resolve().parents[1].joinpath("src", "agent_loop.py").read_text()
R1 = "The room doesn't move for a second. Then Ana Reed lets out a breath and stands. "
R2 = "The room doesn't move for a second. Ana Reed sits back down at the table. "


@pytest.fixture(autouse=True)
def _reading_call_off(monkeypatch):
    """ORW-1300: these tests script the narrator's own turn with a stub model, which is the reading-call-off (rollback) path."""
    monkeypatch.setenv("ORWELL_READING_CALL", "0")


@pytest.fixture(autouse=True)
def _clean():
    from src import guard_cuts, one_check
    one_check.reset_registry()
    guard_cuts.reset_for_tests()
    yield
    one_check.reset_registry()
    guard_cuts.reset_for_tests()


def _settings(monkeypatch, one_check=True, no_stitch=True):
    from src import settings as st
    real = st.get_setting
    vals = {"game_one_check": one_check, "game_one_check_no_stitch": no_stitch}
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: vals[k] if k in vals else real(k, d))


def test_the_setting_is_off_by_default_and_inert_without_the_check(monkeypatch):
    from src import agent_loop as al
    from src import settings as st
    assert "game_one_check_no_stitch" in st.DEFAULT_SETTINGS and st.DEFAULT_SETTINGS["game_one_check_no_stitch"] is None  # ORW-1306: listed (the settings route ignores unlisted keys); unset follows the deployment
    _settings(monkeypatch, one_check=False, no_stitch=True)
    assert not al.one_check_no_stitch("game")
    _settings(monkeypatch, one_check=True, no_stitch=True)
    assert al.one_check_no_stitch("game") and not al.one_check_no_stitch("casting")


def test_an_unreadable_setting_keeps_todays_paths(monkeypatch):
    from src import agent_loop as al
    from src import settings as st

    def boom(k, d=None):
        raise RuntimeError("x")
    monkeypatch.setattr(st, "get_setting", boom)
    assert al._no_stitch_setting() is False


def test_the_turn_flag_needs_the_check_on():
    assert "_oc_no_stitch = _oc_on and _no_stitch_setting()" in SRC


def test_each_stitch_path_stands_down_under_the_flag():
    assert len(re.findall(r'\("", _clean\) if _oc_no_stitch else _orphan_continuation_split\(', SRC)) == 2, "orphan-continuation cut: mid-loop and flush"
    assert len(re.findall(r"not _oc_no_stitch(?: and|\s+#)[^\n]*\n?[^\n]*_replays_shown\(_clean, full_response\)", SRC)) == 2, "replay guard: mid-loop and flush"
    assert "if _is_live_game and not tool_blocks and _scene_broken:\n            _cut_retry = None if _oc_no_stitch else _scene_cut_retry_directive(" in SRC, "scene-cut re-voice"
    assert "not (_oc_owns_pd and not _oc_done) and not _oc_no_stitch and not _pd_rewrite_used" in SRC, "the quiet notools continuation (ORW-408 redo)"
    assert "_ann_active and not (oc_defer and _no_stitch_setting()) and chat_helpers.is_announcement_tail(part)" in SRC, "announcement tail"


def test_the_flag_never_touches_a_path_that_cuts_a_wrong_fact():
    assert "if _oc_on and all(_oc_defers(r) for r in _oc_belt.BELT_RULES):  # ORW-1249 S9" in SRC  # the round-end excision belt stays under S9 alone
    assert "if not (_oc_owns_pd and not _oc_done) and (_pd_rw_cont or" in SRC  # the post-redo hard-fact drop stays


def test_the_announcement_tail_is_kept_for_the_check_only_under_the_flag(monkeypatch):
    from routes import chat_helpers as ch
    from src import agent_loop as al
    monkeypatch.setattr(ch, "is_announcement_tail", lambda part: "Backyard" in part)
    owner = "o-s13a"

    def run(oc_defer, flag):
        _settings(monkeypatch, one_check=True, no_stitch=flag)
        al._ANN_HELD[owner] = __import__("time").monotonic()
        try:
            return asyncio.run(al._pre_emission_outcome_guard("Backyard. Now.", owner, oc_defer=oc_defer))
        finally:
            al._ANN_HELD.pop(owner, None)
    assert "Backyard" not in run(True, False)  # the check judging, flag off: the tail is cut as today
    assert "Backyard" in run(True, True)  # flag on: kept for the check
    assert "Backyard" not in run(False, True)  # the check not judging: the flag changes nothing


# ---- the real loop with a stub narrator: a round that re-tells the shown scene ----------------------------------------------------------------------

def _replay_turn(monkeypatch, no_stitch):
    _settings(monkeypatch, one_check=True, no_stitch=no_stitch)
    from src import guard_cuts
    shown, _c, _r = _drive2(monkeypatch, [{"deltas": [R1], "calls": CALLS}, {"deltas": [R2]}])
    return shown, guard_cuts


def test_with_the_flag_the_replay_guard_does_not_cut_a_round_the_check_judges_whole(monkeypatch):
    shown, _ = _replay_turn(monkeypatch, True)
    assert "sits back down" in shown, shown


def test_without_the_flag_the_replay_guard_cuts_as_today(monkeypatch):
    shown, _ = _replay_turn(monkeypatch, False)
    assert "sits back down" not in shown, shown


def test_unset_it_follows_the_deployment(monkeypatch):
    """ORW-1306: production keeps the paths until the measurement passes; a non-production deployment runs the dev season with them off; an explicit setting wins."""
    from src import agent_loop as al
    from src import settings as st
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: d)
    monkeypatch.delenv("ORWELL_DEPLOYMENT", raising=False)
    assert al._no_stitch_setting() is False
    monkeypatch.setenv("ORWELL_DEPLOYMENT", "dev")
    assert al._no_stitch_setting() is True
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: False if k == "game_one_check_no_stitch" else d)
    assert al._no_stitch_setting() is False


def test_the_guards_below_the_turn_loop_stand_down_with_the_paths_off():
    """ORW-1306: the scene screen, the emptied-chunk cutaway, the round-end excision and the opener refire read the same per-turn switch."""
    for needle in ("not _no_stitch_now() and not ((oc_report", "and not emptied_by_count and not _no_stitch_now()", "if _no_stitch_now():  # ORW-1306: no excision", "and not _premiere_opener_refire_used and not _oc_no_stitch"):
        assert needle in SRC, needle

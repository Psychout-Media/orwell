"""ORW-298 finale walk: player evicted. One file per walk (own staged snapshot copy, own ports) so the CI duration balancer can shard them; the shared helpers live in _orw298_finale_support.py."""
from __future__ import annotations

import pytest

from _orw298_finale_support import *  # noqa: F401,F403
from _orw298_finale_support import (CARD, _N, _finish, _launch, _open, _session, beat_seq, click_continue, eng_state, finale_stack, no_watch_card, pending, player_final_hoh_walk,
                                    typed_next, wait_beat_after, wait_card, wait_until)

pytestmark = pytest.mark.browser  # (the conftest also auto-marks any module that calls sync_playwright)


@pytest.mark.timeout(1500)
def test_player_evicted_at_the_final_3_leaves_no_stranded_continue():
    """The Final HOH evicts the player: the decision step's Continue publishes it, and NOTHING is left to press (no result step, no ceremony left open); the player sits the jury and votes."""
    with finale_stack("evicted") as stack:
        from playwright.sync_api import sync_playwright
        _session(stack, "o298-evicted")
        with sync_playwright() as pw:
            b = _launch(pw)
            page = _open(b, stack)
            # ORW-1195 (Ryne's ruling 2026-12-01): the third-place evictee (here the player) gets goodbyes and an exit interview, so the ceremony is 5 steps (decision, result, goodbye, goodbye, exit-interview), not 2.
            wait_card(page, "Final 2 eviction \u00b7 1 of 5")
            before = beat_seq(stack)
            click_continue(page)
            wait_beat_after(stack, before, "Continue on the decision step")
            for step in ("2 of 5", "3 of 5", "4 of 5"):  # the result, then the two NPC finalists' goodbyes
                wait_card(page, step)
                before = beat_seq(stack)
                click_continue(page)
                wait_beat_after(stack, before, f"Continue on {step}")
            p = wait_until(lambda: (lambda q: q if q and q["kind"] == "exit-interview" else None)(pending(stack)), "the player's own exit-interview decision", 30)
            answer_card(page, p["kind"])  # the exit interview is the player's own decision (a binding card), the last step
            wait_until(lambda: not pending(stack) or pending(stack)["kind"] != "exit-interview", "the exit interview to be answered", 30)
            no_watch_card(page, "after the player's exit interview closed the ceremony")
            p = pending(stack)
            assert not p or p["kind"] != "ceremony-step", f"a ceremony-step is left open after the player's eviction send-off: {p}"
            st = eng_state(stack)
            assert (st.get("player") or {}).get("status") not in (None, "active"), f"the player was not evicted: {st.get('player')}"
            trace = []
            _finish(page, stack, trace, want_kinds=("juror-vote",), forbid_kinds=("finale-statement", "finale-answer"))
            b.close()

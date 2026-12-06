"""ORW-1427 - Stop during a held reply's word-by-word reveal shows the REST of the reply at once.

The game holds a reply until it is checked and then reveals it word by word. Stop used to release the socket round with `_wsResetRound()`, which CANCELS the reveal where it stood, so whether the player kept the whole reply or a
half-revealed bubble depended on whether the run's end had already been processed (a race the m0_3 Stop test hit on CI). The reveal has a `skip()` ("show the rest at once") for exactly this; the Stop handler now calls it on the
sender's round BEFORE the round is released. Source-pinned here (the browser walk in test_m0_3_midgen_join.py is the behavioural gate)."""
from pathlib import Path

SRC = (Path(__file__).resolve().parents[1] / "static" / "js" / "chatStop.js").read_text(encoding="utf-8")


def test_stop_skips_the_reveal_before_it_releases_the_round():
    i = SRC.index("const _stopRound = _wsSenderRound();")
    seg = SRC[i:i + 2200]
    assert "_stopRound._reveal.skip()" in seg, "Stop must show the rest of the reveal at once"
    assert seg.index("_stopRound._reveal.skip()") < seg.index("_wsResetRound();"), "skip before the round is released (reset cancels the reveal)"

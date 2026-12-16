"""ORW-1680: the browser smoke's "trusted drag" check must not judge the engine-status banner. The smoke has no engine, so the banner comes and goes on its own; a window not yet dropped rides
the banner's height, which moved it about 80 px mid-drag (dx 120, dy 8) on three CI runs. The check reads the banner inset before and after the drag and corrects the measured delta by the change."""
import os

SMOKE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "browser_smoke.py")


def test_the_trusted_drag_check_corrects_for_a_banner_that_came_or_went():
    src = open(SMOKE, encoding="utf-8").read()
    i = src.index("kit: trusted drag moves the window")
    block = src[src.rindex("inset_before = page.evaluate", 0, i):i]
    assert "--on-banner-inset" in src[src.rindex("_inset =", 0, i):i]
    assert "page.evaluate(_inset) - inset_before" in block and "k_dy" in block

"""ORW-1680: the browser smoke's "trusted drag" check pins its window, then reads where it starts. The slot engine re-stacks an undragged window (writing its own !important top over the pin) whenever
the engine-status banner shows or clears, which on a slow CI runner can land between the pin and the first read: the window then starts ~145 px lower, meets the bottom clamp and "moves" 8 px (dx 120,
dy 8: main 09:16Z, then #4507 and #4511). The check re-pins and retries when the window is not where it was pinned, so only a drag that fails every try fails the gate."""
import os

SMOKE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "browser_smoke.py")


def test_the_trusted_drag_check_re_pins_and_retries_when_the_window_was_re_stacked_after_the_pin():
    src = open(SMOKE, encoding="utf-8").read()
    i = src.index("kit: trusted drag moves the window")
    block = src[src.rindex("for _attempt in range(3):", 0, i):i]
    assert "_start" in block and 'abs(_start["y"] - 60) > 4' in block and "continue" in block  # not where it was pinned: pin again
    assert "break" in block and "k_dx - DRAG_DX" in block  # a drag that lands in the band ends the tries; the check below judges the last one

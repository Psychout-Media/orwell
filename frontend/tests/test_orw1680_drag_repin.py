"""ORW-1680: the browser smoke's "trusted drag" check pins its window, then reads where it starts. The slot engine re-stacks an undragged window (writing its own !important top over the pin) whenever
the engine-status banner shows or clears, which on a slow CI runner can land between the pin and the first read: the window then starts ~145 px lower, meets the bottom clamp and "moves" 8 px (dx 120,
dy 8: main 09:16Z, then #4507 and #4511). The check re-pins and retries when the window is not where it was pinned, so only a drag that fails every try fails the gate."""
import os

SMOKE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "browser_smoke.py")


def test_only_the_setup_retries_and_the_drag_with_its_check_runs_once():
    src = open(SMOKE, encoding="utf-8").read()
    i = src.index("kit: trusted drag moves the window")
    j = src.rindex("for _attempt in range(3):", 0, i)
    loop_end = src.index('kb = page.query_selector("#ow-smoke-window .ow-titlebar")', j)
    loop, after = src[j:loop_end], src[loop_end:i]
    assert 'abs(_start["y"] - 60) <= 4' in loop and "break" in loop  # re-pin until the window is where it was pinned
    assert "mouse.down" not in loop and "k_dx" not in loop  # the drag is not inside the retry
    assert after.count("mouse.down()") == 1 and "k_dx, k_dy" in after  # it runs once, then the check judges it

"""ORW-1412: what :hover reveals, the keyboard and a finger must reach too (lint over every stylesheet)."""
import kit_lints as k

# Hover-only on purpose, each with its reason: (selector fragment, missing twin).
EXEMPT = [
    (".rail-new-chat:hover::after", "touch"),  # a tooltip; the button itself is always drawn
    (".list-item-plus-label", "touch"),  # a label beside a "+" that is always drawn
    (".doc-editor-textarea:hover", "touch"),  # keeps the caret layer transparent; reveals nothing
    ("::-webkit-scrollbar-thumb:hover", "keyboard"),  # a scrollbar thumb takes no focus
    ("::-webkit-scrollbar-thumb:hover", "touch"),
    (".ow-titlebar:hover .ow-controls", "touch"),  # orwellWindow.js draws the glyphs on touch (ORW-1405)
]


def test_every_hover_reveal_has_a_keyboard_and_a_touch_twin():
    bad = [f"{f}:{line}  {sel}  (no {missing} twin)"
           for f, css in k.read_all(k.STATIC + "/**/*.css").items()
           for line, sel, missing in k.hover_reveal_gaps(css)
           if not any(frag in sel and missing == m for frag, m in EXEMPT)]
    assert not bad, (
        "Revealed on :hover only. Add the same reveal on :focus-visible / :focus-within and under "
        "@media (hover: none):\n" + "\n".join(bad))


def test_the_window_lights_exemption_still_holds():
    js = k.read_all(k.STATIC + "/js/orwellWindow.js")["static/js/orwellWindow.js"]
    assert "@media (hover: none), (pointer: coarse)" in js
    assert ".ow-controls > button:not([disabled])::before" in js


def test_the_lint_names_what_is_missing_and_accepts_the_twins():
    bare = ".x { opacity: 0; } .row:hover .x { opacity: 1; }"
    assert [m for _, _, m in k.hover_reveal_gaps(bare)] == ["keyboard", "touch"]
    # a width-keyed fallback is not a touch fallback
    narrow = bare + " @media (max-width: 768px) { .x { opacity: .5; } }"
    assert [m for _, _, m in k.hover_reveal_gaps(narrow)] == ["keyboard", "touch"]
    ok = bare + " .row:focus-within .x { opacity: 1; } @media (hover: none) { .x { opacity: .5; } }"
    assert k.hover_reveal_gaps(ok) == []

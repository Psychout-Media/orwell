"""ORW-1402 / ORW-1403: two front-end class lints, both ratchets.

1402: the window kit owns geometry, overflow and z-index on its classes
(.ow-window, .ow-body, .ow-sheet) and on its window ids. A rule in a stylesheet
that sets position, size, overflow or z-index on those is a second owner; which
one wins then depends on specificity, not intent. Existing rules are listed in
`kit_geometry_baseline.json` and may only shrink. A new one fails with its file
and line. Colour and material properties stay allowed.

1403: a form left to the browser's own validation shows the browser's bubble.
Every <form> (static HTML or built in JS) must carry novalidate.
"""
import collections
import json
import os

import kit_lints as k

BASELINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kit_geometry_baseline.json")


def _current():
    ids = k.kit_window_ids(k.read_all(k.STATIC + "/js/**/*.js").values())
    found = collections.Counter()
    where = collections.defaultdict(list)
    for f, text in k.read_all(k.STATIC + "/**/*.css").items():
        for line, sel, prop in k.kit_geometry_violations(text, ids):
            key = f"{f}|{sel}|{prop}"
            found[key] += 1
            where[key].append(line)
    return found, where


def test_no_new_rule_sets_geometry_overflow_or_z_on_a_kit_class_or_id():
    with open(BASELINE, encoding="utf-8") as fh:
        base = collections.Counter(json.load(fh))
    found, where = _current()
    new = [f"{key.split('|')[0]}:{where[key][-1]}  {key.split('|')[1]}  {key.split('|')[2]}"
           for key in found if found[key] > base.get(key, 0)]
    assert not new, (
        "the window kit owns position/size/overflow/z-index on .ow-window, .ow-body, .ow-sheet and its "
        "window ids; theme rules may set colour and material only. New rule(s):\n  " + "\n  ".join(new))


def test_the_baseline_only_shrinks_so_a_removed_rule_is_removed_from_it():
    with open(BASELINE, encoding="utf-8") as fh:
        base = json.load(fh)
    found, _ = _current()
    stale = [key for key, n in base.items() if found.get(key, 0) < n]
    assert not stale, (
        "these baseline entries are gone from the stylesheet; delete them from "
        "tests/kit_geometry_baseline.json (the ratchet only goes down):\n  " + "\n  ".join(stale))


def test_no_stylesheet_rule_forces_geometry_on_a_kit_class_or_id_with_important():
    ids = k.kit_window_ids(k.read_all(k.STATIC + "/js/**/*.js").values())
    bad = [f"{f}:{line}  {sel}  {prop}" for f, text in k.read_all(k.STATIC + "/**/*.css").items() for line, sel, prop in k.kit_geometry_important(text, ids)]
    assert not bad, "!important on a kit-owned property is a fight the kit cannot win later (ORW-1402):\n  " + "\n  ".join(bad)


def test_the_important_scanner_sees_important_and_ignores_plain_rules():
    css = "#a.ow-window { max-width: 500px !important; color: red !important; }\n.ow-body { overflow: auto; }\n"
    assert k.kit_geometry_important(css, {"a"}) == [(1, "#a.ow-window", "max-width")]


def test_the_scanner_flags_geometry_on_a_kit_class_and_id_but_not_colour():
    css = (
        ".ow-window .ow-body { overflow: auto; color: red; }\n"
        "/* .ow-sheet { z-index: 9; } */\n"
        "#styled-confirm-overlay { position: fixed; background: blue; }\n"
        "@media (max-width: 600px) {\n  .ow-sheet { height: 50dvh; }\n}\n"
        ".other { overflow: hidden; }\n"
        "body.house-theme .ow-window { background: black; backdrop-filter: blur(4px); }\n"
    )
    got = k.kit_geometry_violations(css, {"styled-confirm-overlay"})
    assert got == [
        (1, ".ow-window .ow-body", "overflow"),
        (3, "#styled-confirm-overlay", "position"),
        (5, ".ow-sheet", "height"),
    ]


def test_every_form_in_the_game_build_carries_novalidate():
    bad = []
    for f, text in {**k.read_all(k.STATIC + "/**/*.html"), **k.read_all(k.STATIC + "/js/**/*.js")}.items():
        bad += [f"{f}:{n}" for n in k.forms_without_novalidate(text)]
    assert not bad, "a form without novalidate shows the browser's own validation bubble: " + ", ".join(bad)


def test_the_form_scanner_catches_static_and_js_built_forms():
    assert k.forms_without_novalidate('<form id="a">\n<form novalidate>\n<FORM class="x" action="y">') == [1, 3]
    assert k.forms_without_novalidate("const f = document.createElement('form');\nf.id = 'x';") == [1]
    assert k.forms_without_novalidate("const f = document.createElement('form'); f.noValidate = true;") == []

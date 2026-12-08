"""ORW-1414 (HIG class R): a scroll started by script is instant when the player turned motion off.

CSS motion already honours prefers-reduced-motion; a scrollIntoView / scrollTo with a smooth
behaviour does not. Every such site asks the one helper, js/orwellMotion.js.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "static"
HELPER = STATIC / "js" / "orwellMotion.js"


def _sources():
    for path in sorted(STATIC.rglob("*")):
        rel = path.relative_to(STATIC).as_posix()
        if path.suffix not in (".js", ".html") or path == HELPER:
            continue
        if rel.startswith(("lib/", "js/lib/", "vendor/")) or rel.endswith(".min.js"):
            continue
        yield rel, path.read_text(encoding="utf-8")


def test_no_script_names_a_smooth_scroll_outside_the_helper():
    smooth = re.compile(r"""(['"`])smooth\1""")
    bad = [
        f"{rel}:{n}"
        for rel, text in _sources()
        for n, line in enumerate(text.splitlines(), 1)
        if smooth.search(line) and not line.lstrip().startswith(("//", "*"))
        # In a page, "smooth" can be an ordinary name (a backdrop button); only a behaviour counts.
        and (rel.endswith(".js") or "ehavior" in line)
    ]
    assert not bad, "pass scrollBehavior() from js/orwellMotion.js instead of 'smooth': " + ", ".join(bad)


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
@pytest.mark.parametrize("reduce,expected", [(True, "auto"), (False, "smooth"), (None, "smooth")])
def test_the_helper_follows_the_players_setting(reduce, expected):
    # None = a browser without matchMedia: the helper must not throw.
    match = "undefined" if reduce is None else (
        "(q) => ({ matches: q === '(prefers-reduced-motion: reduce)' && %s })" % json.dumps(reduce))
    script = (
        "globalThis.window = { matchMedia: %s };" % match
        + "const m = await import(%s);" % json.dumps(HELPER.as_uri())
        + "console.log(JSON.stringify([m.scrollBehavior(), window.orwellScrollBehavior(), m.prefersReducedMotion()]));"
    )
    out = subprocess.run(["node", "--input-type=module", "-e", script],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == [expected, expected, bool(reduce)]


def test_the_streaming_chat_catch_up_jumps_when_motion_is_off():
    ui = (STATIC / "js" / "ui.js").read_text(encoding="utf-8")
    step = ui[ui.index("function _smoothScrollStep"):ui.index("let _lastStepAt")]
    assert "prefersReducedMotion()" in step


def test_the_helper_is_loaded_on_the_sign_in_page_and_precached():
    login = (STATIC / "login.html").read_text(encoding="utf-8")
    assert re.search(r'<script type="module"[^>]*src="/static/js/orwellMotion\.js"', login)
    assert "'/static/js/orwellMotion.js'" in (STATIC / "sw.js").read_text(encoding="utf-8")

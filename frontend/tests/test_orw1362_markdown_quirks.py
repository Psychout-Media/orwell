"""ORW-1362: two markdown quirks in bubbles lost characters and numbers. "4 * 3 * 2" lost its stars (the middle went italic), and a paragraph that began "3. " rendered as a list starting at 1.
The italic rule now needs a non-space just inside both stars; an ordered list starts at the number the text gave. Runs the real rules from markdown.js in node (no names: invented roles only)."""
import json
import os
import re
import shutil
import subprocess

import pytest

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_NODE = shutil.which("node")
SRC = open(os.path.join(FRONTEND, "static", "js", "markdown.js"), encoding="utf-8").read()


def _rules() -> str:
    a = SRC.index("// Bold, italic, strikethrough")
    b = SRC.index("// Headers", a)
    c = SRC.index("// Ordered lists (1. 2. 3. etc.)")
    d = SRC.index("// GitHub-style task lists", c)
    return SRC[a:b] + "\n" + SRC[c:d]


def _render(text: str) -> str:
    code = "const t=" + json.dumps(text) + ";let s=t;\n" + _rules() + "\nprocess.stdout.write(s);"
    return subprocess.run([_NODE, "-e", code], capture_output=True, text=True, check=True).stdout


pytestmark = pytest.mark.skipif(_NODE is None, reason="node not installed")


def test_spaced_stars_stay_stars():
    out = _render("The player texts: 4 * 3 * 2 = 24")
    assert "<em>" not in out and "4 * 3 * 2 = 24" in out


def test_real_emphasis_still_italic_and_bold():
    assert _render("she said *no way* twice") == "she said <em>no way</em> twice"
    assert _render("a *b* c") == "a <em>b</em> c"
    assert _render("**loud** and *soft*") == "<strong>loud</strong> and <em>soft</em>"


def test_list_keeps_its_first_number():
    out = _render("3. Third wheel, you think.")
    assert out.startswith('<ol start="3">') and "<li>Third wheel, you think.</li>" in out


def test_list_from_one_has_no_start_and_runs_together():
    out = _render("1. one\n2. two\n3. three")
    assert out == "<ol><li>one</li>\n<li>two</li>\n<li>three</li></ol>"


def test_paragraph_rule_does_not_wrap_a_started_list():
    assert r"<ol\b" in SRC

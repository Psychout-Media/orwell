"""ORW-1686: the reading call's schema descriptions and prompt state rules as meanings. A quoted spoken example, an "in words like" list or an "e.g." list teaches the model to match a phrase
instead of reading what the player does, and a short list of samples is exactly what the short-list guard (ORW-511) exists to keep out. Docstrings are exempt (they are for the maintainer)."""
import ast
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "reading_call.py"
QUOTED = re.compile(r'["“”]')
LIST_INTRO = re.compile(r"\b(?:words like|in words like|such as|e\.g\.|for example|for instance)\b", re.I)


# Known exceptions (ORW-1686): the three description edits that removed these samples cut dev corpus moves from 47/48 to 24/48 and were reverted (12-17), so the old text stands until each is redone one description at a
# time and measured on dev. Exact snippets only: any NEW quoted example or example list still fails.
KNOWN_EXCEPTIONS = (
    "in words like dibs or I'll take it",
    "(dibs, I'll take this one, putting their things on it, claiming the one by the window or in a named bedroom)",
    "(\"if I win, I'd keep you\")",
    "(\"ugh, I want to leave\")",
)


def _prompt_strings():
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    docstrings = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body and isinstance(n.body[0], ast.Expr) and isinstance(getattr(n.body[0], "value", None), ast.Constant):
            docstrings.add(id(n.body[0].value))
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings and len(n.value) > 40:
            v = n.value
            for k in KNOWN_EXCEPTIONS:
                v = v.replace(k, "")
            yield n.lineno, v


def test_no_quoted_spoken_example_or_example_list_in_the_schema_or_prompt():
    bad = [(ln, m.group(0)) for ln, v in _prompt_strings() for m in list(QUOTED.finditer(v)) + list(LIST_INTRO.finditer(v))]
    assert bad == [], f"a sample line or example list is back in reading_call.py (state the meaning instead): {bad}"


def test_the_known_exceptions_are_exactly_the_snippets_still_in_the_file():
    text = SRC.read_text(encoding="utf-8")
    raw = "".join(v for _ln, v in ((n.lineno, n.value) for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Constant) and isinstance(n.value, str)))
    assert all(k in raw for k in KNOWN_EXCEPTIONS), "an exception whose line was removed must leave this list (ORW-1686)"


def test_the_guard_sees_a_quoted_example_and_an_example_list():
    assert QUOTED.search('a complaint ("ugh") is talk') and LIST_INTRO.search("in words like dibs or this one") and LIST_INTRO.search("such as a wish")

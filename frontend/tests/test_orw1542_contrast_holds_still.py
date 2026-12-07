"""ORW-1542: the a11y matrix scores text only against a screenshot taken while the text held still."""
import io

import pytest

from test_a11y_xfail_context import a11y  # noqa: F401  (the importable matrix module, reset per test)

_LIGHT, _DARK = (240, 240, 240), (109, 44, 35)


def _run(top):
    return {"key": "contrast:strip:span.name", "surface": "strip", "sample": "name", "pts": [10, 20, 30], "yc": top + 5,
            "x": 5, "y": top, "w": 40, "h": 11, "fg": [22, 25, 31, 1], "fs": 11, "bold": False}


class _Page:
    """A page whose text runs sit where `tops` says on each successive measurement; dark paint everywhere but at row 55."""

    def __init__(self, tops):
        self.tops = list(tops)

    def evaluate(self, *_a):
        return [_run(self.tops.pop(0) if len(self.tops) > 1 else self.tops[0])]

    def add_style_tag(self, **_k):
        return type("S", (), {"evaluate": lambda *_: None})()

    def wait_for_timeout(self, _ms):
        pass

    def screenshot(self):
        image = pytest.importorskip("PIL.Image")
        img = image.new("RGB", (100, 100), _DARK)
        img.paste(_LIGHT, (0, 50, 100, 61))
        out = io.BytesIO()
        img.save(out, "PNG")
        return out.getvalue()


def test_a_run_that_moved_during_the_screenshot_is_measured_again(a11y):  # noqa: F811
    a11y.found.clear()
    a11y.audit_contrast(_Page([10, 50, 50, 50]), "ctx", 100, 100)  # first read at 10, then it slid to 50 (light paint) and stayed
    assert a11y.found == {}


def test_a_real_low_contrast_run_still_fails(a11y):  # noqa: F811
    a11y.found.clear()
    a11y.audit_contrast(_Page([10]), "ctx", 100, 100)
    assert any(k.startswith("contrast:strip:span.name") for k in a11y.found)


def test_a_run_that_never_holds_still_is_reported_and_not_gated(a11y):  # noqa: F811
    a11y.found.clear()
    a11y.audit_contrast(_Page([10, 20, 30, 40, 70, 80]), "ctx", 100, 100)
    assert [k for k in a11y.found if k.startswith("contrast-indeterminate:strip")]
    assert not [k for k in a11y.found if k.startswith("contrast:")]

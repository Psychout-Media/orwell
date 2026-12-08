"""ORW-1415 S1: the fit guard at the other touch sizes (the checks and the sync_playwright browser live in test_orw1415_fit_guard_browser.py)."""
import pytest

from test_orw1415_fit_guard_browser import _browser, judge_size  # noqa: F401 (the fixture)


@pytest.mark.parametrize("size", ["keyboard", "text-200", "landscape"])
def test_every_surface_fits(_browser, size):  # noqa: F811
    judge_size(_browser, size)

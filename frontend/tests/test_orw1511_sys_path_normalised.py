"""ORW-1511: a test that puts an UNNORMALISED path such as "frontend/tests/.." at the front of sys.path makes every src module imported after it carry a __file__ like
".../frontend/tests/../src/x.py". Another test that derives a file's place from a module's __file__ then reads the wrong file (CI 2026-12-04: test_orw480's closer count read 0 of 3
when test_1865 ran first in the same worker). Each sys.path entry a test adds must be a normalised path."""
import os
import pathlib
import re

import pytest

TESTS = pathlib.Path(__file__).resolve().parent
_DOTDOT = re.compile(r"sys\.path\.(?:insert|append)\([^\n]*['\"]\.\.['\"]")


def test_no_test_adds_a_dotdot_path_to_sys_path():
    bad = [p.name for p in sorted(TESTS.glob("test_*.py")) if _DOTDOT.search(p.read_text(encoding="utf-8", errors="ignore"))]
    assert bad == []


@pytest.mark.parametrize("mod", ["src.orwell_photo_brief", "src.act_first"])
def test_src_modules_carry_a_normalised_file_path(mod):
    import importlib
    f = importlib.import_module(mod).__file__
    assert f == os.path.normpath(f) and os.sep + ".." + os.sep not in f

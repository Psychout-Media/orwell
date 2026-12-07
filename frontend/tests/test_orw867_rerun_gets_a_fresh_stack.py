"""ORW-867: a rerun of a test that uses a module-scoped stack fixture gets a FRESH stack (the conftest hook), so a first attempt that consumed the stack's state cannot make the rerun fail by construction.

A stand-in `_stack` fixture counts how many times it was built; the first attempt consumes it and fails; the rerun must see a new one. Roles only; no real stack is booted."""
from __future__ import annotations

import ast
import os
import pathlib
import subprocess
import sys

import conftest
import pytest

BUILDS = []
conftest_dir = pathlib.Path(__file__).resolve().parent


@pytest.fixture(scope="module")
def _stack():
    s = {"n": len(BUILDS) + 1, "consumed": False}
    BUILDS.append(s)
    yield s


@pytest.mark.expected_rerun  # fails once on purpose: not a flake (ORW-229 report)
@pytest.mark.flaky(reruns=1)
def test_a_rerun_boots_a_new_stack_when_the_first_attempt_consumed_the_old_one(_stack):
    if len(BUILDS) == 1:
        # first attempt: consume the shared stack's state, then fail (the hidden first failure)
        _stack["consumed"] = True
        raise AssertionError("first attempt fails after consuming the stack")
    assert len(BUILDS) == 2, "the rerun must have built exactly one new stack"
    assert _stack["consumed"] is False and _stack is BUILDS[1], "the rerun saw the first attempt's consumed stack"


def test_every_module_fixture_that_boots_a_real_stack_is_rebuilt_for_a_rerun():
    """ORW-414: a stack fixture under a new name reused its consumed stack on the rerun (the follow-invite file failed its retry that way)."""
    tests = pathlib.Path(__file__).resolve().parent
    missing = []
    for path in sorted(tests.glob("test_*.py")):
        source = path.read_text(encoding="utf-8")
        if "_boot_stack(" not in source:
            continue
        for node in ast.parse(source).body:
            if not isinstance(node, ast.FunctionDef):
                continue
            shared = any("fixture" in ast.unparse(d) and ("module" in ast.unparse(d) or "class" in ast.unparse(d)) for d in node.decorator_list)
            if shared and "_boot_stack(" in ast.unparse(node) and node.name not in conftest._RERUN_FRESH_FIXTURES:
                missing.append(f"{path.name}::{node.name}")
    assert not missing, f"add these to conftest._RERUN_FRESH_FIXTURES: {missing}"


def test_a_stack_with_its_own_data_dir_keeps_its_own_account_file(tmp_path):
    """ORW-414: two stacks on two workers shared <checkout>/frontend/data/auth.json and set up admins over each other."""
    env = dict(os.environ, ORWELL_DATA_DIR_FE=str(tmp_path), ORWELL_TEST_AUTH_IN_DATA_DIR="1")
    out = subprocess.run([sys.executable, "-c", "from core.auth import DEFAULT_AUTH_PATH; print(DEFAULT_AUTH_PATH)"],
                         cwd=conftest_dir.parent, env=env, capture_output=True, text=True, timeout=60, check=True).stdout.strip().splitlines()[-1]
    assert out == str(tmp_path / "auth.json")
    env.pop("ORWELL_TEST_AUTH_IN_DATA_DIR")  # an install with a moved data folder: the account file stays put
    out = subprocess.run([sys.executable, "-c", "from core.auth import DEFAULT_AUTH_PATH; print(DEFAULT_AUTH_PATH)"],
                         cwd=conftest_dir.parent, env=env, capture_output=True, text=True, timeout=60, check=True).stdout.strip().splitlines()[-1]
    assert out == str(conftest_dir.parent / "data" / "auth.json")

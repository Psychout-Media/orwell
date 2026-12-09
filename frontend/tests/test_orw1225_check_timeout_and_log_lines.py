"""ORW-1225 (c) and (d).

(c) The photo check's wall clock must fit its own token cap. Real checks ran at about 130-150 output tokens a second, so a check that reasons
toward its 8,000-token cap needs more than the old 45 s: two prod checks timed out at exactly 45 s while still inside the budget, and the
out-of-tokens retry (a second call) could never finish inside the same 45 s.

(d) loguru does not interpolate printf-style arguments: `logger.info("x %s", v)` prints "x %s" and drops v. The house-entry gate's
"gate CLEARED" line printed no user and no counts. No module that logs through loguru may pass %-style arguments.
"""
import ast
import asyncio
import importlib
from pathlib import Path

C = importlib.import_module("src.orwell_portrait_check")
P = importlib.import_module("src.orwell_portraits")

FRONTEND = Path(__file__).resolve().parents[1]
OBSERVED_MIN_TOKENS_PER_S = 130  # the slowest rate in the 12-01 trace (2,874 tokens in 22.3 s)


def test_one_check_call_fits_its_token_cap():
    assert C.build_request("m", "data:,", {})["max_tokens"] == C.CHECK_MAX_TOKENS
    assert C.CHECK_MIN_TOKENS_PER_S <= OBSERVED_MIN_TOKENS_PER_S, "the floor rate may not be raised past what real checks did"
    assert C.CHECK_TIMEOUT_S >= C.CHECK_MAX_TOKENS / C.CHECK_MIN_TOKENS_PER_S, "a check reasoning to its cap would time out first"


def test_a_check_longer_than_one_call_still_returns_its_verdict(monkeypatch):
    """Scaled-down form of the card's acceptance (a fake answering after 50 s returns a verdict): a check that takes longer than one call's
    limit, as the out-of-tokens retry does, still lands inside the whole-check budget."""
    verdict = {"ok": True, "problems": []}

    async def slow(*a, **k):
        await asyncio.sleep(0.3)
        return verdict

    monkeypatch.setattr(C, "CHECK_TIMEOUT_S", 0.2)
    monkeypatch.setattr(C, "_call", slow)
    monkeypatch.setattr(C, "check_enabled", lambda user: True)
    monkeypatch.setattr(P, "image_gen_disabled", lambda: False)
    assert asyncio.run(C.check_portrait(b"x", {}, "u")) == verdict


def _printf_style_calls(path: Path):
    tree = ast.parse(path.read_text())
    for n in ast.walk(tree):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
                and n.func.value.id == "logger" and len(n.args) > 1
                and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str) and "%" in n.args[0].value):
            yield n.lineno


def test_no_loguru_module_passes_printf_style_arguments():
    found = {}
    for path in sorted([*FRONTEND.glob("src/*.py"), *FRONTEND.glob("routes/*.py")]):
        if "from loguru import logger" not in path.read_text():
            continue
        lines = list(_printf_style_calls(path))
        if lines:
            found[path.name] = lines
    assert not found, f"loguru prints these format strings unfilled (use an f-string): {found}"


def test_the_scan_sees_a_printf_style_call(tmp_path):
    """Positive control: the scan is not blind."""
    p = tmp_path / "m.py"
    p.write_text('from loguru import logger\nlogger.info("gate CLEARED for %s", k)\nlogger.info(f"fine {k}")\n')
    assert list(_printf_style_calls(p)) == [2]

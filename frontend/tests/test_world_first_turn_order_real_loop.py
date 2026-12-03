"""World first, slice S2 (ORW-1247 / TC-2.1): the real loop. Real engine + the real FE turn route + a scripted OpenAI-compatible stub as the FAKE MODEL, with ORWELL_WORLD_FIRST on for the whole stack.

SKIPPED until the engine half exists (`settleWorld` / `turnFacts`, slice S1, branch audit/wf-s1): it needs wf-s1 merged first. While the engine has no `settleWorld` this file cannot pass and is skipped with that
reason; once it is present it runs. Each turn must run to a completed reply, settle the world exactly once for its message id (read off the FE's own `[world-first] settled` log line, so a pass cannot be a turn
where the call never ran), hand the narrator a prompt without `feltMinutes`, and write one ledger row that is not a failed turn. Roles only; no player text. Needs the built engine bundle (`npm run build`)."""
from __future__ import annotations

import json
import os
import pathlib

import pytest

import test_m0_3_midgen_join as m03
from test_m0_3_midgen_join import STUB
from test_m0_3_midgen_join import _post_form, _post_json
from _ws_turn_driver import ws_turn

_REPO = pathlib.Path(__file__).resolve().parents[2]
_ENGINE_HAS_SETTLE = any('name: "settleWorld"' in p.read_text(errors="replace") for p in [_REPO / "src" / "surfaces" / "tools" / "registry.ts"] if p.exists())

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(not _ENGINE_HAS_SETTLE, reason="needs wf-s1 merged first: the engine has no settleWorld / turnFacts yet (world first S1), so the real loop cannot settle"),
]


@pytest.fixture(scope="module")
def stack_wf():
    prior = os.environ.get("ORWELL_WORLD_FIRST")
    os.environ["ORWELL_WORLD_FIRST"] = "1"  # the FE subprocess inherits it
    auth_json = pathlib.Path(m03.FRONTEND) / "data" / "auth.json"
    aside = auth_json.with_name("auth.json.wf-s2-aside")
    had = auth_json.exists()
    if had:
        auth_json.replace(aside)
    try:
        yield from m03._boot_stack(auth_user="wfs2")
    finally:
        if auth_json.exists():
            auth_json.unlink()
        if had:
            aside.replace(auth_json)
        if prior is None:
            os.environ.pop("ORWELL_WORLD_FIRST", None)
        else:
            os.environ["ORWELL_WORLD_FIRST"] = prior


def _engine_u(stack, name, args=None):
    r = _post_json(stack["engine"], "/player/call", {"name": name, "args": args or {}}, headers={"X-Orwell-User": "wfs2"})
    assert "result" in r, f"{name} -> {r}"
    return r["result"]


def _log(stack):
    return pathlib.Path(stack["fe_log"]).read_text(errors="replace")


def _rows(stack):
    f = pathlib.Path(stack["fe_data"]) / "orwell_sync_ledger.json"
    if not f.exists():
        return []
    return [e for rows in json.loads(f.read_text()).values() for e in rows]


def test_each_message_settles_the_world_once_and_the_narrator_prompt_is_the_settled_one(stack_wf):
    r = _post_json(stack_wf["fe"], "/api/orwell/new-game", {"playerName": "P", "confirm": True, "seed": 1}, timeout=120, headers=stack_wf["auth"])
    assert r.get("started"), r
    sid = _post_form(stack_wf["fe"], "/api/session", {"name": "wfs2", "model": "stub-narrator", "skip_validation": "true", "endpoint_id": stack_wf["endpoint_id"]}, headers=stack_wf["auth"]).get("id")
    assert sid
    problems = []
    for i, text in enumerate(["Nice to meet you all.", "I wave at everyone.", "Good to be here."] + [f"Plain line number {n}." for n in range(20)]):
        STUB.script.clear()
        STUB.forced_script.clear()
        STUB.script.append({"deltas": ["The house goes on around the player."], "delay": 0})
        log_before, rows_before, req_before = len(_log(stack_wf)), len(_rows(stack_wf)), len(STUB.requests)
        res = ws_turn(stack_wf["fe"], sid, text, timeout=120, client_msg_id=f"wfs2-{i}", headers=stack_wf["auth"])
        if not res["done"] or not res["saved"]:
            problems.append(f"turn {i}: no completed reply")
        new = _log(stack_wf)[log_before:]
        if new.count("[world-first] settled") != 1:
            problems.append(f"turn {i}: expected exactly one settle, saw {new.count('[world-first] settled')}")
        if len(_rows(stack_wf)) != rows_before + 1:
            problems.append(f"turn {i}: expected exactly one new ledger row")
        prompts = [json.dumps(q) for q in STUB.requests[req_before:]]
        if prompts and any("feltMinutes" in p for p in prompts):
            problems.append(f"turn {i}: a prompt or schema sent to the model still mentions feltMinutes")
    import re
    ms = sorted(float(m) for m in re.findall(r"\[world-first\] settled ms=(\d+)", _log(stack_wf)))
    if ms:
        print("WF-DRIFT-KINDS", re.findall(r"\[world-first\] drift kind=(\w+)", _log(stack_wf)))
        print(f"WF-MEASURE drift={_log(stack_wf).count(chr(91) + 'world-first] drift')} settles={len(ms)} p50={ms[len(ms) // 2]:.0f}ms p90={ms[min(len(ms) - 1, int(0.9 * len(ms)))]:.0f}ms max={ms[-1]:.0f}ms")
        if len(ms) >= 20 and ms[min(len(ms) - 1, int(0.9 * len(ms)))] >= 300:
            problems.append("settleWorld p90 is not under the 300 ms budget")
    assert not problems, "; ".join(problems)

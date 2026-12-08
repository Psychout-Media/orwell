"""ORW-1276 (TC-0.17) criterion 2, the real loop: with a stub narrator that finishes about 3 s late, the turn's recorded whole_ms reflects it. Real engine + the real FE turn route + the scripted stub as the model.
The bounds are loose on purpose (a loaded runner): at least the stub's delay, and no more than the client's own measure of the turn plus a margin. Roles only. Needs the built engine bundle."""
from __future__ import annotations

import hashlib
import json
import pathlib
import time

import pytest

import test_m0_3_midgen_join as m03
from test_m0_3_midgen_join import STUB, _post_form, _post_json
from _ws_turn_driver import ws_turn

pytestmark = [pytest.mark.browser]

DELAY_S = 3.0
MARGIN_MS = 5000  # the stamp is the server's stream end, which can land just after the client has its `done`


@pytest.fixture(scope="module")
def stack_wr():
    yield from m03._boot_stack(auth_user="wr1276")


def _lines(path: pathlib.Path, sid_hash: str) -> list:
    if not path.exists():
        return []
    return [d for d in (json.loads(ln) for ln in path.read_text().splitlines() if ln.strip()) if d.get("sid") == sid_hash]


def test_whole_ms_reflects_a_slow_narrator(stack_wr):
    r = _post_json(stack_wr["fe"], "/api/orwell/new-game", {"playerName": "P", "confirm": True, "seed": 1}, timeout=120, headers=stack_wr["auth"])
    assert r.get("started"), r
    sid = _post_form(stack_wr["fe"], "/api/session", {"name": "wr1276", "model": "stub-narrator", "skip_validation": "true", "endpoint_id": stack_wr["endpoint_id"]}, headers=stack_wr["auth"]).get("id")
    assert sid
    STUB.script.clear()
    STUB.forced_script.clear()
    STUB.reading_script.clear()
    STUB.script.append({"deltas": ["The house settles in around the table."], "delay": DELAY_S})
    started = time.monotonic()
    res = ws_turn(stack_wr["fe"], sid, "I take a look around.", timeout=120, client_msg_id="wr1276-0", headers=stack_wr["auth"])
    client_ms = (time.monotonic() - started) * 1000
    assert res["done"] and res["saved"], res
    assert not STUB.script, "the narrator never took the delayed reply"
    path = pathlib.Path(stack_wr["fe_data"]) / "ttfw.jsonl"
    sid_hash = hashlib.sha1(res["canonical"].encode()).hexdigest()[:10]
    deadline = time.time() + 30
    while not _lines(path, sid_hash) and time.time() < deadline:
        time.sleep(0.2)
    lines = _lines(path, sid_hash)
    assert len(lines) == 1, f"one timing line for the one turn, got {lines}"
    whole = lines[0]["whole_ms"]
    assert DELAY_S * 1000 <= whole <= client_ms + MARGIN_MS, f"whole_ms={whole} client_ms={client_ms:.0f}"

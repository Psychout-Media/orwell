"""ORW-1306 PR 1: instrumentation for hold-until-checked. The honest added wait of the hold (``held_ms``: first prose taken into the hold to the checked reply delivered)
goes on the ``[held-reply]`` log line and the turn's timing row, and the season report shows its p50/p90. Two structural-zero counters prove nothing is replaced on screen:
``screen-replace:realign`` (a body replace forwarded during a game turn) and ``held-second-delivery`` (the hold delivering after it already delivered). Ints and counter names only.
Stubbed narrator, invented names."""
import asyncio
import json
import logging
import re

import pytest

from test_orw1235_whole_reply import _run
from test_orw408_sentence_rewrite import CLEAN_A, TAIL

pytestmark = pytest.mark.usefixtures("presence_wall_count_only")


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("ORWELL_READING_CALL", "0")
    monkeypatch.setenv("ORWELL_TTFW_FILE", str(tmp_path / "ttfw.jsonl"))
    from src import orwell_ttfw
    orwell_ttfw.clear_ring()
    yield tmp_path / "ttfw.jsonl"
    orwell_ttfw.clear_ring()


@pytest.fixture
def counted(monkeypatch):
    """Every counter name noted through the sync ledger, in order (the real ledger still counts)."""
    from src import orwell_sync_ledger as led
    names: list = []
    real = led.note_counter

    def spy(user, name, n=1):
        names.append(str(name))
        return real(user, name, n)
    monkeypatch.setattr(led, "note_counter", spy)
    return names


# ── the real loop, one stubbed held game turn ───────────────────────────────────────────────────
def test_a_held_turn_logs_and_rows_held_ms_and_the_zero_counters_stay_zero(monkeypatch, caplog, _env, counted):
    caplog.set_level(logging.INFO)
    shown, cont, _ = _run(monkeypatch, [CLEAN_A, "Rain taps the glass. ", TAIL], "")
    assert shown.strip() and cont == []
    line = [r.getMessage() for r in caplog.records if "[held-reply]" in r.getMessage()]
    assert len(line) == 1
    m = re.search(r" held_ms=(\d+) ", line[0])
    assert m and int(m.group(1)) >= 0, line[0]
    rows = [json.loads(x) for x in _env.read_text().splitlines()]
    assert len(rows) == 1 and isinstance(rows[0]["held_ms"], int) and rows[0]["held_ms"] >= 0
    assert rows[0]["held_ms"] <= rows[0]["ttfw_ms"], "the hold's wait is part of the wait to the delivered reply"
    assert {"ts", "sid", "ttfw_ms", "whole_ms", "pre_ms"} <= set(rows[0]), "the existing fields stay"
    assert "screen-replace:realign" not in counted and "held-second-delivery" not in counted


def test_an_unheld_game_turn_rows_held_ms_null(monkeypatch, _env, counted):
    from src import settings as st
    real = st.get_setting
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: False if k == "game_hold_until_checked" else real(k, d))
    _run(monkeypatch, [CLEAN_A, TAIL], "")
    rows = [json.loads(x) for x in _env.read_text().splitlines()]
    assert len(rows) == 1 and rows[0]["held_ms"] is None
    assert "held-second-delivery" not in counted


# ── the hold itself ──────────────────────────────────────────────────────────────────────────────
def _evt(d):
    return f"data: {json.dumps(d)}\n\n"


def _drive_hold(events):
    from src.agent_loop import _HeldReply
    h = _HeldReply("orw1306-hold")

    async def go():
        out = []
        for e in events:
            out += await h.feed(e)
        return out + h.finish()
    return h, asyncio.get_event_loop().run_until_complete(go())


def test_one_delivery_counts_nothing_and_measures_the_wait(counted):
    h, out = _drive_hold([_evt({"delta": "One line. "}), _evt({"delta": "Two."}), _evt({"type": "metrics", "data": {}}), "data: [DONE]\n\n"])
    assert sum(1 for o in out if '"delta"' in o) == 1
    assert isinstance(h.held_ms, int) and h.held_ms >= 0
    assert "held-second-delivery" not in counted


def test_a_forced_second_flush_is_counted(counted):
    _, out = _drive_hold([_evt({"delta": "One line. "}), _evt({"type": "metrics", "data": {}}), _evt({"delta": "Late prose."}), "data: [DONE]\n\n"])
    assert sum(1 for o in out if '"delta"' in o) == 2, "the hold's behaviour is unchanged: it still delivers the late prose"
    assert counted.count("held-second-delivery") == 1


def test_no_prose_held_means_no_held_ms():
    h, _ = _drive_hold([_evt({"type": "narrator_paused"}), _evt({"type": "metrics", "data": {}}), "data: [DONE]\n\n"])
    assert h.held_ms is None


# ── the route's forwarded realign ────────────────────────────────────────────────────────────────
def test_a_forwarded_realign_in_a_game_turn_is_counted_and_not_outside_one(counted):
    from routes import chat_routes as cr
    cr._note_screen_replace("orw1306-route", True)
    assert counted == ["screen-replace:realign"]
    cr._note_screen_replace("orw1306-route", False)
    assert counted == ["screen-replace:realign"], "a non-game turn is not counted"


def test_the_route_counts_before_it_forwards_the_realigned_body():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "routes" / "chat_routes.py").read_text()
    i_count = src.index("_note_screen_replace(_user, ctx.game_active)")
    i_yield = src.index("yield f'data: {json.dumps({\"type\": \"realign_body\", \"text\": full_response})}")
    assert 0 < i_yield - i_count < 300, "the counter sits on the forwarding branch, right before the yield"


# ── the season report ────────────────────────────────────────────────────────────────────────────
def _rows_and_ttfw(tmp_path, held_values, counters=None):
    from src import orwell_accuracy_report as ar
    p = tmp_path / "t.jsonl"
    lines = []
    for i, v in enumerate(held_values):
        row = {"ts": 1000.0 + i, "sid": "a", "ttfw_ms": 9000, "whole_ms": 9500, "pre_ms": None}
        if v is not None:
            row["held_ms"] = v
        lines.append(json.dumps(row))
    p.write_text("\n".join(lines) + "\n")
    rows = [{"ts": 1_000_000 + i * 1000, "sentencesCut": 0, "counters": dict(counters or {}) if i == 0 else {}} for i in range(max(1, len(held_values)))]
    return ar, ar.report_from_rows(rows, ttfw_path=str(p))


def test_report_gives_held_p50_and_p90_over_rows_that_carry_it(tmp_path):
    ar, r = _rows_and_ttfw(tmp_path, [100, 200, 300, 400, 500, 600, 700, 800, 900, 1000, None, None])
    assert r["heldAddedN"] == 10 and r["heldAddedP50Ms"] == 600 and r["heldAddedP90Ms"] == 1000
    assert "hold added p50 600ms p90 1000ms, 10 turns" in ar.format_line("p", "s1", r)


def test_report_held_is_null_when_no_row_carries_it(tmp_path):
    ar, r = _rows_and_ttfw(tmp_path, [None, None, None])
    assert r["heldAddedP50Ms"] is None and r["heldAddedP90Ms"] is None and r["heldAddedN"] == 0
    assert "hold added n/a" in ar.format_line("p", "s1", r)


def test_report_shows_the_zero_counters_next_to_the_stitch_gate(tmp_path):
    ar, r = _rows_and_ttfw(tmp_path, [None])
    assert r["screenReplaceRealign"] == 0 and r["heldSecondDelivery"] == 0
    assert "screen replaces 0, second deliveries 0 (both 0 under the hold)" in ar.format_line("p", "s1", r)
    ar, r = _rows_and_ttfw(tmp_path, [None], counters={"screen-replace:realign": 2, "held-second-delivery": 1})
    assert r["screenReplaceRealign"] == 2 and r["heldSecondDelivery"] == 1
    line = ar.format_line("p", "s1", r)
    assert "stitch gate (ORW-1306)" in line and "screen replaces 2, second deliveries 1" in line

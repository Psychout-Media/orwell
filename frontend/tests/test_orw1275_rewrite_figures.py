"""ORW-1275 (TC-0.16): the report counts a reply written twice by the checks (target under 5%) and, separately, a rewrite the player asked for
(reported, no target, never in the 5% figure). Invented ids only; numbers, never text."""
import importlib
import re
from pathlib import Path

import pytest

ledger = importlib.import_module("src.orwell_sync_ledger")
report = importlib.import_module("src.orwell_accuracy_report")
FE = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _tmp_store(tmp_path, monkeypatch):
    monkeypatch.setattr(ledger, "LEDGER_PATH", tmp_path / "orwell_sync_ledger.json")
    monkeypatch.setenv("ORWELL_TTFW_FILE", str(tmp_path / "ttfw.jsonl"))
    ledger.clear("p")


def _turn(**kw):
    ledger.record_turn("p", session="s1", **kw)


def test_the_fixture_season_is_8_of_39_and_a_player_rewrite_is_apart():
    for _ in range(7):
        _turn(counters={"reply-redo": 1})     # 7 replies stitched from two generations
    _turn(counters={"reply-redo": 1})         # plus one regenerate: 8 of 39
    for _ in range(31):
        _turn()
    r = ledger.accuracy_report("p")
    assert r["turns"] == 39 and r["redoTurns"] == 8 and round(r["redoRate"], 2) == 0.2  # 8/39 = 20.5%
    assert any("replies written twice" in a for a in report.alarms(r)) if hasattr(report, "alarms") else r["redoRate"] >= report.REDO_MAX_RATE


def test_a_player_asked_rewrite_is_its_own_figure_and_never_in_the_redo_rate():
    ledger.note_counter("p", "player-rewrite")
    _turn()
    for _ in range(19):
        _turn()
    r = ledger.accuracy_report("p")
    assert r["playerRewriteTurns"] == 1
    assert r["redoTurns"] == 0 and r["redoRate"] == 0.0
    assert "player-asked rewrites 1 (no target)" in report.format_line("p", "1", r)


def test_the_page_sends_the_flag_only_for_the_players_re_narrate_and_the_server_counts_it():
    ws = (FE / "static/js/orwellWs.js").read_text()
    assert re.search(r"rewrite: payload\.rewrite === true \? true : undefined", ws)
    actions = (FE / "static/js/chatMessageActions.js").read_text()
    assert actions.count("chatState._playerRewrite = true") == 1   # regenerateFrom only (not edit, resend or continue)
    chat = (FE / "static/js/chat.js").read_text()
    assert "chatState._playerRewrite = false" in chat and chat.count("rewrite: _playerRewriteSend") == 2
    routes = (FE / "routes/ws_routes.py").read_text()
    assert 'd.get("rewrite") is True' in routes and '"player-rewrite"' in routes

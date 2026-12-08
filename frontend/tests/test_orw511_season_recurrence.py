"""ORW-511: each started season logs how much of it repeats the remembered seasons: counts only."""
import logging

from src import orwell_recent_seasons as rs


def test_each_recorded_season_logs_its_repeat_counts_and_no_values(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(rs, "LEDGER_PATH", tmp_path / "recent.json")
    with caplog.at_level(logging.INFO, logger=rs.logger.name):
        rs.record_season("u", {"names": ["Role Alpha", "Role Bravo"], "hometowns": ["Town One"]})
        rs.record_season("u", {"names": ["role alpha", "Role Charlie"], "hometowns": ["Town Two"]})
    lines = [r.getMessage() for r in caplog.records if "[season-recurrence]" in r.getMessage()]
    assert lines == ["[season-recurrence] against 0 earlier season(s): names=0/2 hometowns=0/1",
                     "[season-recurrence] against 1 earlier season(s): names=1/2 hometowns=0/1"]
    assert "Role" not in " ".join(lines) and "Town" not in " ".join(lines)

"""ORW-1310 (TC-4.10): an overseer `escalate` verdict raises a RED alarm, on by default, with =0 as the rollback."""
import routes.admin_health_routes as ahr
from src import log_rings
from src.settings import overseer_escalate_alarm_enabled


def _escalate(user):
    log_rings.record_overseer("escalation", "stall", "the fix is outside the levers", lever="escalate", ok=False, user=user)


def test_setting_is_on_by_default_zero_rolls_it_back_and_flags_off_wins(monkeypatch):
    monkeypatch.delenv("ORWELL_OVERSEER_ESCALATE_ALARM", raising=False)
    monkeypatch.delenv("ORWELL_FLAGS_OFF", raising=False)
    assert overseer_escalate_alarm_enabled() is True
    monkeypatch.setenv("ORWELL_OVERSEER_ESCALATE_ALARM", "0")
    assert overseer_escalate_alarm_enabled() is False
    monkeypatch.setenv("ORWELL_OVERSEER_ESCALATE_ALARM", "1")
    assert overseer_escalate_alarm_enabled() is True
    monkeypatch.setenv("ORWELL_FLAGS_OFF", "1")
    assert overseer_escalate_alarm_enabled() is False


def test_escalate_raises_the_alarm_unless_rolled_back(monkeypatch):
    monkeypatch.delenv("ORWELL_FLAGS_OFF", raising=False)
    _escalate("role-a")
    monkeypatch.setenv("ORWELL_OVERSEER_ESCALATE_ALARM", "0")
    assert ahr._overseer_escalations("role-a") == 0
    monkeypatch.delenv("ORWELL_OVERSEER_ESCALATE_ALARM", raising=False)
    n = ahr._overseer_escalations("role-a")
    assert n >= 1
    codes = {a["code"] for a in ahr._compute_alarms({}, overseer_escalations=n)}
    assert "overseer-escalate" in codes
    assert "overseer-escalate" not in {a["code"] for a in ahr._compute_alarms({})}


def test_another_users_escalation_does_not_count(monkeypatch):
    monkeypatch.setenv("ORWELL_OVERSEER_ESCALATE_ALARM", "1")
    monkeypatch.delenv("ORWELL_FLAGS_OFF", raising=False)
    _escalate("role-b")
    assert ahr._overseer_escalations("role-c-nobody") == 0

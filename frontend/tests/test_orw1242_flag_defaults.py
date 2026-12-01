"""ORW-1242: the repo defaults equal what production runs. act-first and commit-from-plan are ON unless switched off. Invented data only."""
import pytest

from src import act_first, plan_commit
from src.settings import DEFAULT_SETTINGS

MODULES = [
    (act_first, "ORWELL_ACT_FIRST", "act_first_enabled"),
    (plan_commit, "ORWELL_COMMIT_FROM_PLAN", "commit_from_plan_enabled"),
]


@pytest.mark.parametrize("mod,env,setting", MODULES)
def test_default_is_on_with_nothing_set(monkeypatch, mod, env, setting):
    monkeypatch.delenv(env, raising=False)
    assert DEFAULT_SETTINGS[setting] is True
    assert mod.enabled() is True


@pytest.mark.parametrize("mod,env,setting", MODULES)
@pytest.mark.parametrize("off", ["0", "false", "off", "no", " OFF "])
def test_env_off_switch_still_turns_it_off(monkeypatch, mod, env, setting, off):
    monkeypatch.setenv(env, off)
    assert mod.enabled() is False


@pytest.mark.parametrize("mod,env,setting", MODULES)
@pytest.mark.parametrize("on", ["1", "true", "on", "yes"])
def test_env_on_still_turns_it_on(monkeypatch, mod, env, setting, on):
    monkeypatch.setenv(env, on)
    assert mod.enabled() is True

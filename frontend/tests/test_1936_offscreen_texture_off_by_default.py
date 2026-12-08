"""0070 / ORW-1526 — the overheard sound lines are ON by default (built means on) and cost nothing once written.

#1936 shipped the setting off because nothing showed the prose. The engine now attaches it to real overhears.
This pins (1) the default, (2) that "off" makes ZERO model resolves / engine reads / writes and no strict-policy
failure, (3) that only a real boolean True counts, and (4) that a written bank asks no model for anything. Roles only.
"""
import asyncio
import importlib

import pytest

T = importlib.import_module("src.orwell_offscreen_texture")
settings_mod = importlib.import_module("src.settings")


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


def test_the_sound_lines_are_on_by_default():
    assert settings_mod.DEFAULT_SETTINGS["offscreen_texture_enrichment"] is True
    assert T.enrichment_enabled() is True


@pytest.fixture
def switched_off(monkeypatch):
    monkeypatch.setattr(settings_mod, "get_setting", lambda k, d=None: False if k == "offscreen_texture_enrichment" else d)


@pytest.fixture
def spies(monkeypatch):
    calls = {"resolve": 0, "skeletons": 0, "write": 0}
    cast = importlib.import_module("src.orwell_cast_authoring")
    engine = importlib.import_module("src.orwell_engine")

    async def resolver(owner):
        calls["resolve"] += 1

        async def _fn(messages):
            return "prose"
        return _fn

    async def skeletons(user=None):
        calls["skeletons"] += 1
        return [{"tone": "hushed", "brief": "two people talking very low", "wanted": 6}]

    async def write(tone, lines, user=None):
        calls["write"] += 1
        return {"ok": True}

    monkeypatch.setattr(cast, "_resolve_llm_fn", resolver)
    monkeypatch.setattr(engine, "get_offscreen_scene_skeletons", skeletons)
    monkeypatch.setattr(engine, "record_offscreen_scene_texture", write)
    return calls


def test_disabled_run_enrich_makes_no_model_call_engine_read_or_write(spies, switched_off):
    res = _run(T.run_enrich("u"))
    assert res == {"voiced": 0, "total": 0, "reason": "disabled"}
    assert spies == {"resolve": 0, "skeletons": 0, "write": 0}


def test_disabled_run_enrich_records_no_strict_policy_failure(monkeypatch, spies, switched_off):
    ep = importlib.import_module("src.enrichment_policy")
    seen = []
    monkeypatch.setattr(ep, "is_strict", lambda: True)
    monkeypatch.setattr(ep, "record_failure", lambda *a, **k: seen.append(a))
    _run(T.run_enrich("u"))
    assert seen == [], "a deliberately-off enrichment must not light the strict 'unwired class' ledger"


def test_disabled_kickoff_schedules_nothing(monkeypatch, spies, switched_off):
    async def go():
        T.kickoff_enrich("u")
        await asyncio.sleep(0)  # let any (wrongly) scheduled task run
        return list(T._IN_FLIGHT)

    in_flight = _run(go())
    assert "u" not in in_flight and spies == {"resolve": 0, "skeletons": 0, "write": 0}


def test_the_default_writes_what_the_engine_asks_for(spies):
    res = _run(T.run_enrich("u"))
    assert res["voiced"] == 1 and spies["write"] == 1 and spies["resolve"] == 1


def test_a_written_bank_resolves_no_model(monkeypatch, spies):
    engine = importlib.import_module("src.orwell_engine")

    async def nothing(user=None):
        return []

    monkeypatch.setattr(engine, "get_offscreen_scene_skeletons", nothing)
    assert _run(T.run_enrich("u")) == {"voiced": 0, "total": 0}
    assert spies["resolve"] == 0 and spies["write"] == 0


def test_the_setting_is_read_through_get_setting(monkeypatch):
    monkeypatch.setattr(settings_mod, "get_setting", lambda k, d=None: True if k == "offscreen_texture_enrichment" else d)
    assert T.enrichment_enabled() is True
    monkeypatch.setattr(settings_mod, "get_setting", lambda k, d=None: (_ for _ in ()).throw(RuntimeError("x")))
    assert T.enrichment_enabled() is False  # fail-closed


@pytest.mark.parametrize("raw", ["false", "False", "0", "no", "off", "", 0, 1, "true", "yes", None, [], {}])
def test_only_a_real_boolean_true_turns_it_on(monkeypatch, raw):
    """bool("false") is True — a serialized/malformed setting must never switch the paid calls on."""
    monkeypatch.setattr(settings_mod, "get_setting", lambda k, d=None: raw if k == "offscreen_texture_enrichment" else d)
    assert T.enrichment_enabled() is False, repr(raw)

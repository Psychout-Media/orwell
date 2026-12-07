"""ORW-1529: the inherited teacher and reminder-synthesis features are off in the game build even if their saved settings are on; the inherited workspace (ORWELL_GAME_BUILD=0) keeps them."""
import pathlib

import src.settings as settings
from routes import skills_routes

_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _teacher_for(monkeypatch, game_build: str):
    monkeypatch.setenv("ORWELL_GAME_BUILD", game_build)
    asked = []
    monkeypatch.setattr(settings, "get_setting", lambda key, default=None: (asked.append(key), {"teacher_enabled": True, "teacher_model": "t"}.get(key, default))[1])
    import src.endpoint_resolver as resolver
    import src.llm_core as llm
    monkeypatch.setattr(resolver, "resolve_endpoint", lambda *a, **k: ("http://worker", "w", {}))
    monkeypatch.setattr(llm, "list_model_ids", lambda *a, **k: [])
    import src.ai_interaction as ai
    monkeypatch.setattr(ai, "_resolve_model", lambda spec: ("http://teacher", spec, {}))
    return skills_routes._resolve_audit_models()[3], asked


def test_the_game_build_has_no_audit_teacher_even_when_it_is_saved_on(monkeypatch):
    teacher, asked = _teacher_for(monkeypatch, "1")
    assert teacher is None
    assert "teacher_model" not in asked


def test_the_inherited_workspace_keeps_its_audit_teacher(monkeypatch):
    teacher, _ = _teacher_for(monkeypatch, "0")
    assert teacher == ("http://teacher", "t", {})


def test_the_takeover_and_the_reminder_sentence_are_gated_on_the_game_build():
    loop = (_ROOT / "src" / "agent_loop.py").read_text(encoding="utf-8")
    assert "if not _is_teacher_run and not guide_only and not _game_build():" in loop
    notes = (_ROOT / "routes" / "note_routes.py").read_text(encoding="utf-8")
    assert 'llm_on = not game_build_enabled() and bool(settings.get("reminder_llm_synthesis", False))' in notes

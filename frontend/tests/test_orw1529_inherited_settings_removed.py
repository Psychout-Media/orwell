"""ORW-1529: the inherited teacher and reminder-synthesis settings are gone, with the code only they drove.

Both came with the vendored workspace and are not part of the game (Coordinator triage 2026-12-06: remove them).
"""
import asyncio
import importlib.util
from pathlib import Path

from src.settings import DEFAULT_SETTINGS

FE = Path(__file__).resolve().parents[1]
GONE_KEYS = ("teacher_model", "teacher_enabled", "reminder_llm_synthesis")


def _read(rel: str) -> str:
    return (FE / rel).read_text(encoding="utf-8")


def test_the_settings_are_not_defaults_any_more():
    assert [k for k in GONE_KEYS if k in DEFAULT_SETTINGS] == []


def test_no_teacher_escalation_module_or_tool():
    from src.agent_tools import TOOL_TAGS
    from src.tool_schemas import FUNCTION_TOOL_SCHEMAS

    assert importlib.util.find_spec("src.teacher_escalation") is None
    assert "ask_teacher" not in TOOL_TAGS
    assert "ask_teacher" not in {s["function"]["name"] for s in FUNCTION_TOOL_SCHEMAS}


def test_nothing_still_names_a_removed_setting_or_surface():
    needles = GONE_KEYS + ("ask_teacher", "run_teacher_inline", "teacher_takeover", "set-reminder-llm-toggle")
    # `teacher_model` also names a field stored on a saved skill; those files keep reading old skill data.
    skill_data = {
        "services/memory/skill_format.py", "services/memory/skills.py", "routes/skills_routes.py",
        "routes/backup_routes.py", "src/tool_implementations.py", "src/agent_loop.py",
    }
    hits = []
    for pattern in ("app.py", "src/**/*.py", "routes/**/*.py", "services/**/*.py", "static/js/**/*.js", "static/*.html"):
        for path in FE.glob(pattern):
            rel = path.relative_to(FE).as_posix()
            text = path.read_text(encoding="utf-8")
            hits += [(rel, n) for n in needles if n in text and not (n == "teacher_model" and rel in skill_data)]
    assert hits == []


def test_a_reminder_carries_the_note_and_calls_no_model(monkeypatch, tmp_path):
    """A settings file saved before the removal may still say synthesis is on: it is ignored."""
    import src.llm_core
    from routes import note_routes

    async def _boom(*a, **k):
        raise AssertionError("a reminder must not call a model")

    monkeypatch.setattr(src.llm_core, "llm_call_async", _boom)
    monkeypatch.chdir(tmp_path)
    out = asyncio.run(note_routes.dispatch_reminder(
        title="Title", note_body="Body", note_id="", queue_browser=False,
        settings_override={"reminder_channel": "browser", "reminder_llm_synthesis": True},
    ))
    assert "synthesis" not in out

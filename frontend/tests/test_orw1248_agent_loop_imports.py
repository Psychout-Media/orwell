"""ORW-1248: a helper deleted from `agent_loop` while another file still imports it fails only when that import line runs (often inside a function, so the suites that never reach it stay
green). Every `from src.agent_loop import X` in the tree, at any depth, must name something `agent_loop` really has. Roles only."""
import ast
import importlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".venv", "node_modules", "__pycache__", "data", "covdata", "static"}


def _py_files():
    for p in ROOT.rglob("*.py"):
        if SKIP_DIRS.intersection(p.relative_to(ROOT).parts):
            continue
        yield p


def test_every_name_imported_from_agent_loop_exists():
    al = importlib.import_module("src.agent_loop")
    missing = []
    for path in _py_files():
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "src.agent_loop" and node.level == 0:
                for alias in node.names:
                    if alias.name != "*" and not hasattr(al, alias.name):
                        missing.append(f"{path.relative_to(ROOT)}:{node.lineno} imports {alias.name}")
    assert not missing, "imports of names agent_loop no longer has:\n" + "\n".join(missing)


def test_the_diary_room_guard_does_not_depend_on_the_loop_for_the_name_check():
    from src.diary_room_named import player_named_diary_room
    assert player_named_diary_room("take me to the diary room") is True
    assert player_named_diary_room("take me to the kitchen") is False

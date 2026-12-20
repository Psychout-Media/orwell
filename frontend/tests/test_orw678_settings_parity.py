"""ORW-678: portrait_brief_enabled was off by default in production while the tests turned it on, so rounds of work never reached players.

CI: a boolean setting that ships OFF may be switched on by tests only for the reasons below; any new one fails here. RUNTIME: the admin health names the settings an install runs differently from the default.

ORW-1522 (built means on): every boolean setting that ships OFF, and every front-end ``ORWELL_*`` switch that is off when unset, says ``ships-off: ORW-<card> <what it waits on>`` in its comment.
The engine half of the same rule is ``tests/unit/flagInventory.test.ts`` (an engine-only change skips this suite).
"""
import ast
import glob
import inspect
import os
import re
from collections import Counter

from src.settings import DEFAULT_SETTINGS

_HERE = os.path.dirname(__file__)
#: settings that ship off ON PURPOSE and whose "on" behaviour is tested ahead of the switch
_OFF_ON_PURPOSE = {
    "act_first_enabled": "ORW-1014 PR 2: the act-first round, off until measured",
    "teacher_enabled": "ORW-1529: inherited workspace only; its test checks it does nothing in the game build",
    "game_one_check_capture": "ORW-1737: a kit-only diagnostic (week.sh turns it on); its tests turn it on to read the file it writes",
}


def _tests_that_enable(key: str) -> list:
    pat = re.compile(r"""["']""" + key + r"""["']\s*:\s*(True|"on"|"true")|["']""" + key + r"""["'],\s*True|k == ["']""" + key + r"""["']\s*else|""" + key + r"""["']\]\s*=\s*True""")
    return [os.path.basename(f) for f in glob.glob(os.path.join(_HERE, "test_*.py"))
            if os.path.basename(f) != os.path.basename(__file__) and pat.search(open(f, encoding="utf-8").read())]


def test_no_test_turns_on_a_shipped_off_setting_unannounced():
    surprises = {k: hits for k, v in DEFAULT_SETTINGS.items() if v is False and k not in _OFF_ON_PURPOSE for hits in [_tests_that_enable(k)] if hits}
    assert surprises == {}, f"tests exercise settings that ship OFF (turn them on by default, or say why here): {surprises}"


_MARK = re.compile(r"ships-off: ORW-\d+")
_ROOT = os.path.dirname(_HERE)
_TRUE, _FALSE = {"1", "true", "yes", "on"}, {"0", "false", "no", "off"}

#: opt-in env names that are NOT feature switches (ops, security, diagnostics, test seams), plus overrides of a feature whose own default is on
_NOT_A_FEATURE = {
    "ORWELL_FLAGS_OFF": "diagnostic: the all-off profile",
    "ORWELL_UPDATE_SUDO": "ops", "ORWELL_UPDATE_DIRECT": "ops", "ORWELL_UPDATE_RESET_SUDO": "ops", "ORWELL_UPDATE_RESET_DIRECT": "ops",
    "ORWELL_OOBE_RESET_SUDO": "ops", "ORWELL_OOBE_RESET_DIRECT": "ops",
    "ORWELL_ENGINE_MULTIUSER": "ops: the deploy sets it",
    "ORWELL_ALLOW_PRIVATE_CALDAV": "security opt-in",
    "ORWELL_ROOT_OPS_WITHOUT_AUTH": "security opt-in",
    "ORWELL_ALLOW_FLOOR_START": "test seam: starting on the fallback cast is refused by ruling",
    "ORWELL_DISABLE_MCP": "kill switch", "ORWELL_DISABLE_IMAGE_GEN": "kill switch",
    "ORWELL_IMAGE_GEN_NEW_ACCOUNTS": "ops: non-prod image spend guard",
    "ORWELL_OVERSEER": "legacy override; the overseer's own default is active",
    "ORWELL_OVERSEER_EXPLAIN": "diagnostic: model text for the admin log (ORW-1238)",
    "ORWELL_KIT_RUN": "ORW-1737: set only by the rehearsal kit's stage script; the one-check capture is a diagnostic that writes only in a kit run",
}
_MARKED_ELSEWHERE: dict = {}


def _opt_in_names(scope, constants) -> set:
    """The ORWELL_* names ``scope`` reads that are OFF when unset: compared with a truthy word and never with a falsy one."""
    held: dict = {}  # local variable -> env name
    truthy, falsy = set(), set()

    def names_in(node) -> set:
        found = set()
        for n in ast.walk(node):
            if isinstance(n, ast.Call) and n.args and ast.unparse(n.func) in ("os.getenv", "os.environ.get", "_os.getenv", "_os.environ.get"):
                if len(n.args) > 1 and isinstance(n.args[1], ast.Constant) and str(n.args[1].value).lower() in _TRUE:
                    continue  # unset reads as on
                a = n.args[0]
                v = a.value if isinstance(a, ast.Constant) else constants.get(getattr(a, "id", None))
                if isinstance(v, str) and v.startswith("ORWELL_"):
                    found.add(v)
            elif isinstance(n, ast.Name) and n.id in held:
                found.add(held[n.id])
        return found

    nodes = list(ast.walk(scope))
    for n in nodes:
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name):
            for name in names_in(n.value):
                held[n.targets[0].id] = name
    for n in nodes:
        if not isinstance(n, ast.Compare):
            continue
        read, other = names_in(n.left), n.comparators[0]
        if not read:
            continue
        if isinstance(other, (ast.Tuple, ast.Set, ast.List)):
            words = {e.value for e in other.elts if isinstance(e, ast.Constant)}
        elif isinstance(other, ast.Constant):
            words = {other.value}
        else:
            words = set(constants.get(getattr(other, "id", None)) or ())
        if words & _TRUE and not words & _FALSE:
            truthy.update(read)
        elif words & _FALSE:
            falsy.update(read)
    return truthy - falsy


def _constants(tree) -> dict:
    out = {}
    for n in tree.body:
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name):
            v = n.value.args[0] if isinstance(n.value, ast.Call) and n.value.args else n.value
            try:
                out[n.targets[0].id] = ast.literal_eval(v)
            except ValueError:
                pass
    return out


def _unmarked_switches(source: str) -> set:
    """Opt-in ORWELL_* switches in ``source`` whose function (or module statement, with the comment above it) lacks the ships-off mark."""
    tree, lines = ast.parse(source), source.splitlines()
    constants = _constants(tree)
    scopes = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    scopes += [n for n in tree.body if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    bad = set()
    for scope in scopes:
        names = _opt_in_names(scope, constants) - set(_NOT_A_FEATURE) - set(_MARKED_ELSEWHERE)
        if not names:
            continue
        start = scope.lineno - 1
        while start and lines[start - 1].lstrip().startswith("#"):
            start -= 1
        if not _MARK.search("\n".join(lines[start:scope.end_lineno])):
            bad |= names
    return bad


def test_an_off_env_switch_names_the_card_it_waits_on():
    files = [os.path.join(_ROOT, "app.py")] + [f for d in ("src", "routes", "core", "services") for f in glob.glob(os.path.join(_ROOT, d, "**", "*.py"), recursive=True)]
    bad = {os.path.relpath(f, _ROOT): sorted(names) for f in files for names in [_unmarked_switches(open(f, encoding="utf-8").read())] if names}
    assert bad == {}, f"switches that are off when unset: turn them on, or write 'ships-off: ORW-<card> <what it waits on>' in the comment: {bad}"


def test_the_switch_scan_sees_a_new_dark_switch():
    dark = 'import os\ndef f():\n    """ORW-1: a feature."""\n    raw = (os.getenv("ORWELL_NEW") or "").lower()\n    return raw in ("1", "true")\n'
    assert _unmarked_switches(dark) == {"ORWELL_NEW"}  # a card number alone is not the mark
    assert _unmarked_switches(dark.replace("ORW-1: a feature.", "ships-off: ORW-1 a ruling.")) == set()
    assert _unmarked_switches('import os\ndef f():\n    return os.environ.get("ORWELL_NEW", "") not in ("0", "off")\n') == set()
    assert _unmarked_switches('import os\nON = os.environ.get("ORWELL_NEW") == "1"\n') == {"ORWELL_NEW"}


def test_an_off_setting_names_the_card_it_waits_on():
    from src import settings
    lines = inspect.getsource(settings).splitlines()
    bad = []
    for key, value in DEFAULT_SETTINGS.items():
        if value is not False:
            continue
        i = next(i for i, line in enumerate(lines) if line.lstrip().startswith(f'"{key}":'))
        start = i
        while lines[start - 1].lstrip().startswith("#"):
            start -= 1
        if not _MARK.search("\n".join(lines[start:i + 1])):
            bad.append(key)
    assert bad == [], f"settings that ship off: turn them on, or write 'ships-off: ORW-<card> <what it waits on>' in the comment above: {bad}"


def test_every_setting_is_read_somewhere():
    """ORW-1527: a switch nothing reads promises a feature that does not exist."""
    files = [f for d in ("src", "routes", "core", "services", os.path.join("static", "js")) for ext in ("py", "js")
             for f in glob.glob(os.path.join(_ROOT, d, "**", f"*.{ext}"), recursive=True)]
    files += [os.path.join(_ROOT, "app.py"), os.path.join(_ROOT, "static", "index.html")]
    source = "\n".join(open(f, encoding="utf-8", errors="ignore").read() for f in files)  # includes settings.py, so its own default entry counts once
    named = Counter(re.findall(r"\w+", source))
    unread = [k for k in DEFAULT_SETTINGS if named[k] < 2]
    assert unread == [], f"settings nothing reads: delete them, or build what they switch: {unread}"


def test_health_names_the_settings_off_their_default(monkeypatch):
    from routes import admin_health_routes as h
    from src import settings
    monkeypatch.setattr(settings, "load_settings", lambda: {**DEFAULT_SETTINGS, "portrait_brief_enabled": False})
    out = h._settings_parity_section()
    assert out == {"portrait_brief_enabled": False}

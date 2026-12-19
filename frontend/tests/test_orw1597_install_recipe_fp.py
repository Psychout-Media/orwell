"""ORW-1597: only a change to HOW deploy/orwell-update.sh installs forces the full reinstall; any other edit of the updater does not.

Before: the install record mixed in a hash of the updater's WHOLE text, so every edit of the script (a comment, a log line, the
ORW-1700 artifact picker) made the next update on every box run a full `npm ci` + `pip install` + /play build, which saturated
the shared storage. Now the record mixes in the fingerprint of the install RECIPE only: the lines between `# >>> install-recipe`
and `# <<< install-recipe` markers (no comments, blank lines, echo lines or indentation).

Proves: the recipe fingerprint ignores comment-only and unrelated edits and changes with any install line; an unreadable file or
a broken set of markers gives a value that never matches (always the full install); every install command of the forward update
sits inside a marked region (a test that fails when an install line could change without the fingerprint changing); and, on the
sandboxed box of test_orw229_update_fast_path.py running the REAL script, a box recorded by the old whole-file rule does ONE full
install, after which unrelated updater edits do not reinstall and an install-line edit does.

Name-agnostic: roles only, no houseguests.
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from test_orw229_update_fast_path import _npm_work, _pip, _recorded, _update, fbox  # noqa: F401  (fixture)
from test_update_script_failure_revert import _combined, pytestmark  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]
UPDATE_PATH = ROOT / "deploy" / "orwell-update.sh"
UPDATE = UPDATE_PATH.read_text()


def _fn(name):
    return re.search(rf"^{name}\(\) \{{.*?^\}}\n", UPDATE, re.S | re.M).group(0)


def _recipe_fp(path: Path) -> str:
    r = subprocess.run(["bash", "-c", f'set -euo pipefail; {_fn("install_recipe_fp")}\ninstall_recipe_fp "$1"', "_", str(path)],
                       capture_output=True, text=True, timeout=30)
    return r.stdout.strip() if r.returncode == 0 else f"<rc={r.returncode}>"


def _copy(tmp_path, text, name="orwell-update.sh") -> Path:
    p = tmp_path / name
    p.write_text(text)
    return p


def _sub(text, old, new):
    assert text.count(old) == 1, f"edit anchor not unique: {old!r}"
    return text.replace(old, new)


def _artifact_picker_edit(text):
    """An edit of the ORW-1700 artifact code (unrelated to how the box installs)."""
    head = re.search(r"^# ── ORW-1700 — the CI build artifact, SHADOW MODE.*\n", text, re.M).group(0)
    return _sub(text, head, head + "# (edited) the picker now also logs its choice\n_ART_EDITED=1\n")


# ═════════════════════════════════════════════ the fingerprint itself ═══════════════════════════════════════════
def test_the_recipe_fingerprint_is_a_stable_sha256_of_the_marked_install_lines(tmp_path):
    fp = _recipe_fp(UPDATE_PATH)
    assert re.fullmatch(r"[0-9a-f]{64}", fp), fp
    assert _recipe_fp(_copy(tmp_path, UPDATE)) == fp


UNRELATED = {
    "a comment-only edit": lambda t: t.replace("set -euo pipefail\n", "set -euo pipefail\n# an unrelated comment\n", 1),
    "a comment inside a recipe region": lambda t: _sub(t, "install_frontend_deps() {   # cwd = frontend/\n",
                                                        "install_frontend_deps() {   # cwd = frontend/\n  # a new note\n"),
    "a log line inside a recipe region": lambda t: _sub(t, 'echo "==> full engine install (npm ci): ${ENGINE_PLAN#*:}"',
                                                        'echo "==> FULL engine install (npm ci): ${ENGINE_PLAN#*:}"'),
    "a re-indented recipe line": lambda t: _sub(t, "    lowprio ./.venv/bin/pip install -q -r requirements.lock.txt\n",
                                               "      lowprio ./.venv/bin/pip install -q -r requirements.lock.txt\n"),
    "the ORW-1700 artifact picker": _artifact_picker_edit,
    "the lowprio wrapper (scheduling, not what is installed)": lambda t: _sub(t, "command -v nice >/dev/null 2>&1 && pre+=(nice -n 19)",
                                                                               "command -v nice >/dev/null 2>&1 && pre+=(nice -n 18)"),
    "a new unrelated function": lambda t: t + "\nsome_new_helper() { :; }\n",
}


@pytest.mark.parametrize("what", list(UNRELATED))
def test_an_edit_that_does_not_change_how_the_box_installs_keeps_the_fingerprint(tmp_path, what):
    edited = UNRELATED[what](UPDATE)
    assert edited != UPDATE
    assert _recipe_fp(_copy(tmp_path, edited)) == _recipe_fp(UPDATE_PATH)


INSTALL = {
    "a flag on the full npm ci": ("    lowprio npm ci\n    ;;\nesac", "    lowprio npm ci --foreground-scripts\n    ;;\nesac"),
    "the build-tools restore": ("lowprio npm install --include=dev --no-save --prefer-offline --no-audit --no-fund",
                                "lowprio npm install --include=dev --no-save --no-audit --no-fund"),
    "the engine build": ("  lowprio npm run build\n", "  lowprio npm run build -- --minify\n"),
    "the prune": ("lowprio npm prune --omit=dev ||", "lowprio npm prune --omit=dev --omit=optional ||"),
    "the pinned pip install": ("lowprio ./.venv/bin/pip install -q -r requirements.lock.txt",
                               "lowprio ./.venv/bin/pip install -q --no-deps -r requirements.lock.txt"),
    "the unpinned pip install": ("lowprio ./.venv/bin/pip install -q -r requirements.txt",
                                 "lowprio ./.venv/bin/pip install -q -U -r requirements.txt"),
    "_PLAY_BUILD_CMD": ("npm ci --prefer-offline --ignore-scripts --no-audit --no-fund && npm run build'",
                        "npm ci --prefer-offline --no-audit --no-fund && npm run build'"),
    "the /play build environment": ("LANG=C.UTF-8 npm_config_cache=", "LANG=C.UTF-8 NODE_OPTIONS=--max-old-space-size=2048 npm_config_cache="),
    "the /play source export": ("archive --format=tar HEAD frontend/web frontend/static/js |",
                                "archive --format=tar HEAD frontend/web frontend/static |"),
    "the onnxruntime install skip": ('export ONNXRUNTIME_NODE_INSTALL="${ONNXRUNTIME_NODE_INSTALL:-skip}"',
                                     'export ONNXRUNTIME_NODE_INSTALL="${ONNXRUNTIME_NODE_INSTALL:-}"'),
}


@pytest.mark.parametrize("what", list(INSTALL))
def test_a_change_to_an_install_line_changes_the_fingerprint(tmp_path, what):
    old, new = INSTALL[what]
    assert _recipe_fp(_copy(tmp_path, _sub(UPDATE, old, new))) != _recipe_fp(UPDATE_PATH)


@pytest.mark.parametrize("damage", ["no markers", "an unclosed region", "a stray close", "a nested open", "unreadable"])
def test_a_recipe_that_cannot_be_read_whole_gives_no_fingerprint(tmp_path, damage):
    text = {
        "no markers": re.sub(r"^\s*# (>>>|<<<) install-recipe.*\n", "", UPDATE, flags=re.M),
        "an unclosed region": UPDATE + "\n# >>> install-recipe: trailing\nnpm ci\n",
        "a stray close": UPDATE + "\n# <<< install-recipe\n",
        "a nested open": UPDATE.replace("# >>> install-recipe", "# >>> install-recipe\n# >>> install-recipe", 1),
        "unreadable": UPDATE,
    }[damage]
    p = _copy(tmp_path, text)
    if damage == "unreadable":
        p = tmp_path / "missing.sh"
    assert not re.fullmatch(r"[0-9a-f]{64}", _recipe_fp(p))


def test_no_fingerprint_means_a_value_that_never_matches_and_the_record_uses_the_recipe_not_the_whole_file():
    head = UPDATE.split("APP_DIR_EXPLICIT=", 1)[0]
    assert '__INSTALL_RECIPE_FP="$(install_recipe_fp "${BASH_SOURCE[0]:-}")' in head
    assert '[[ -n "$__INSTALL_RECIPE_FP" ]] || __INSTALL_RECIPE_FP="unknown-$$-${RANDOM}"' in head
    assert "__UPDATER_FP" not in UPDATE, "the whole-file hash is gone from the record"
    for name in ("engine_deps_fp", "frontend_deps_fp", "play_inputs_fp"):
        assert "recipe=%s" in _fn(name) and '"$__INSTALL_RECIPE_FP"' in _fn(name), name
    assert "RECIPE" not in _fn("play_source_fp"), "a rollback still matches a kept /play build on its source only"


# ═════════════════════════════════════ every install command is inside a recipe region ═══════════════════════════
_INSTALL_CMD = re.compile(r"\bnpm (ci|install|i|prune|rebuild|run build|update)\b|\bpip3? install\b|_PLAY_BUILD_CMD|ONNXRUNTIME_NODE_INSTALL|\bpython3? -m venv\b|archive --format=tar HEAD frontend/web")
# Install commands that deliberately stay OUTSIDE the recipe, each for a stated reason. A change to one of these lines fails this
# test until it is either moved into a region or re-listed here on purpose.
_OUTSIDE_OK = {
    # restore_build (a revert / --rollback): the record is deleted before it runs, so the next update installs in full anyway
    '( cd "$APP_DIR" && npm ci --prefer-offline && npm run build ) || return 1',
    '( cd "$APP_DIR" && npm prune --omit=dev ) || echo "WARN: npm prune --omit=dev failed (dev deps remain; harmless)"',
    '( cd "$APP_DIR" && npm ci --omit=dev --prefer-offline ) || return 1',
    # npm_env_fp: hashes the npm environment (already part of the record on its own), installs nothing
    "env | LC_ALL=C grep -E '^(npm_config_|NPM_CONFIG_|ONNXRUNTIME_NODE_INSTALL|NODE_ENV=)' | LC_ALL=C sort || true",
}


def _outside_install_lines(text):
    out, on = [], False
    for raw in text.splitlines():
        line = raw.strip()
        if re.match(r"# >>> install-recipe", line):
            on = True
            continue
        if re.match(r"# <<< install-recipe", line):
            on = False
            continue
        line = re.sub(r"\s+#\s.*$", "", line)   # a trailing comment is not a command
        if on or not line or line.startswith("#") or line.startswith("echo "):
            continue
        if _INSTALL_CMD.search(line):
            out.append(line)
    return out


def test_every_install_command_of_the_update_is_inside_a_recipe_region():
    stray = [line for line in _outside_install_lines(UPDATE) if line not in _OUTSIDE_OK]
    assert not stray, "install lines outside a `# >>> install-recipe` region (their changes would not force a reinstall):\n" + "\n".join(stray)
    missing = _OUTSIDE_OK - set(_outside_install_lines(UPDATE))
    assert not missing, f"allow-list entries no longer in the script (remove them): {missing}"


def test_the_guard_catches_an_install_line_added_outside_the_recipe():
    edited = UPDATE.replace("build_artifact_compare || true\n", "build_artifact_compare || true\nlowprio npm ci --omit=optional\n", 1)
    assert "lowprio npm ci --omit=optional" in _outside_install_lines(edited)


# ═════════════════════════════════════ the real script on the sandboxed box ═════════════════════════════════════
def _old_rule(text):
    """This updater with the record rule it replaces: a hash of the WHOLE file (what every box was recorded by before ORW-1597)."""
    return _sub(text, '__INSTALL_RECIPE_FP="$(install_recipe_fp "${BASH_SOURCE[0]:-}")"',
                '__INSTALL_RECIPE_FP="$( { sha256sum < "${BASH_SOURCE[0]}" || shasum -a 256 < "${BASH_SOURCE[0]}"; } 2>/dev/null | cut -d\' \' -f1 || true)"'
                ).replace("recipe=%s", "updater=%s")


def _play_calls(calls):
    return [c for c in calls if c.startswith("npm ci --prefer-offline --ignore-scripts")]


def test_a_box_recorded_by_the_old_rule_installs_in_full_once_then_unrelated_updater_edits_do_not_reinstall(fbox):
    new = fbox.script.read_text()
    fbox.script.write_text(_old_rule(new))
    fbox.put(play="1")
    _recorded(fbox)                                            # recorded by the old whole-file rule
    fbox.script.write_text(new)                                # the first update with this updater
    fbox.put(fe="3")
    r, calls = _update(fbox)
    assert r.returncode == 0, _combined(r)
    assert "npm ci" in calls and _pip(calls), "an old record never matches: one full install"
    assert _play_calls(calls), "and one /play build"

    fbox.script.write_text(_artifact_picker_edit(new) + "\n# an unrelated comment\n")
    fbox.put(fe="4")
    r, calls = _update(fbox)
    assert r.returncode == 0, _combined(r)
    assert not _npm_work(calls) and not _pip(calls), "unrelated updater edits: no npm ci, no pip, no /play build"
    assert "engine unchanged since the last successful update" in r.stdout

    fbox.put(src="5")                                          # engine code only: the build tools come back, no npm ci
    r, calls = _update(fbox)
    assert r.returncode == 0, _combined(r)
    assert "npm ci" not in calls and not _pip(calls)
    assert "npm install --include=dev --no-save --prefer-offline --no-audit --no-fund" in calls


def test_an_install_line_edit_of_the_updater_still_forces_one_full_reinstall(fbox):
    fbox.put(play="1")
    _recorded(fbox)
    text = fbox.script.read_text()
    fbox.script.write_text(_sub(text, "lowprio ./.venv/bin/pip install -q -r requirements.lock.txt",
                                "lowprio ./.venv/bin/pip install -q --no-cache-dir -r requirements.lock.txt"))
    fbox.put(fe="3")
    r, calls = _update(fbox)
    assert r.returncode == 0, _combined(r)
    assert "npm ci" in calls and _pip(calls) and _play_calls(calls), "how the box installs changed: the full install"
    fbox.put(fe="4")
    r, calls = _update(fbox)
    assert r.returncode == 0, _combined(r)
    assert not _npm_work(calls) and not _pip(calls), "recorded by the new recipe: it skips again"


def test_bash_parses_the_updater():
    if shutil.which("bash") is None:
        pytest.skip("bash required")
    assert subprocess.run(["bash", "-n", str(UPDATE_PATH)]).returncode == 0

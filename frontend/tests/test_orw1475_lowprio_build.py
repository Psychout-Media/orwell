"""ORW-1475: the update's heavy build steps run at the lowest CPU priority and in the idle IO class, so the build still serving keeps answering (2026-12-18: two updates took the production host to a load of
44-50 on 8 cores and about 46% IO pressure for 1-2 minutes). Source pins on deploy/orwell-update.sh plus a real-bash run of the wrapper itself."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

UPDATE = (Path(__file__).resolve().parents[2] / "deploy" / "orwell-update.sh").read_text()

# the heavy calls of the forward update: each must go through `lowprio`
HEAVY = [
    r"lowprio \./\.venv/bin/pip install -q -r requirements\.lock\.txt",
    r"lowprio \./\.venv/bin/pip install -q -r requirements\.txt",
    r"if ! lowprio npm install --include=dev --no-save",
    r"^\s+lowprio npm ci$",
    r"^\s+lowprio npm run build$",
    r"lowprio npm prune --omit=dev",
    r'lowprio bash -c "\$_PLAY_BUILD_CMD"',
    r"lowprio runuser -u",
    r'if lowprio node "\$\{APP_DIR\}/dist/embedWorker\.js" --prefetch',
]


def test_every_heavy_forward_build_step_goes_through_lowprio():
    for pat in HEAVY:
        assert re.search(pat, UPDATE, re.M), f"not wrapped in lowprio: {pat}"


def test_no_bare_heavy_call_is_left_in_the_forward_update():
    """A bare `npm ci` / `npm run build` / `pip install` at the start of a line outside the rollback-restore path (restore_build, which must stay quick) is a regression."""
    restore = re.search(r"^restore_build\(\) \{.*?^\}", UPDATE, re.M | re.S).group(0)
    rest = UPDATE.replace(restore, "")
    for m in re.finditer(r"^\s*(npm (ci|run build|prune|install)|\./\.venv/bin/pip install)\b", rest, re.M):
        raise AssertionError(f"a heavy build step runs at normal priority: {m.group(0).strip()}")


def test_the_rollback_path_stays_at_normal_priority():
    restore = re.search(r"^restore_build\(\) \{.*?^\}", UPDATE, re.M | re.S).group(0)
    assert "lowprio" not in restore


def test_lowprio_runs_the_command_and_passes_its_status(tmp_path):
    fn = re.search(r"^lowprio\(\) \{.*?^\}", UPDATE, re.M | re.S).group(0)
    out = subprocess.run(["bash", "-c", fn + '\nlowprio bash -c \'echo nice=$(ps -o ni= -p $$ | tr -d " "); exit 3\''], capture_output=True, text=True)
    assert out.returncode == 3 and "nice=19" in out.stdout, out
    off = subprocess.run(["bash", "-c", "ORWELL_UPDATE_LOWPRIO=0\n" + fn + '\nlowprio bash -c \'echo nice=$(ps -o ni= -p $$ | tr -d " ")\''], capture_output=True, text=True)
    assert "nice=19" not in off.stdout, off

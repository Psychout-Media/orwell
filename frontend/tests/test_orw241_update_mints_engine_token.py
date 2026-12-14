"""ORW-241 (owner decision 12-09): orwell-update.sh mints ORWELL_ENGINE_TOKEN when a box has neither it nor its legacy name, as it mints
the admin token: add-if-absent, drawn fresh (never the admin token's value), never overwriting a box's own. A mint makes the restart
cover both services. These tests run the update's own data/.env reconcile block against temporary files (made-up values only)."""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UPDATE = ROOT / "deploy" / "orwell-update.sh"


def _block() -> str:
    src = UPDATE.read_text(encoding="utf-8")
    start = src.index('PHASE="the data/.env reconcile"')
    end = src.index("# ORW-179: no front-end internal token is minted any more")
    return src[start:end]


def _run(tmp_path: Path, env_text: str) -> tuple[dict, str]:
    app = tmp_path / "app"
    (app / "data").mkdir(parents=True)
    (app / "deploy").mkdir()
    (app / "deploy" / "orwell-env-defaults.sh").write_text(
        (ROOT / "deploy" / "orwell-env-defaults.sh").read_text(encoding="utf-8"), encoding="utf-8")
    env = app / "data" / ".env"
    env.write_text(env_text, encoding="utf-8")
    script = (f"set -euo pipefail\nAPP_DIR='{app}'\nENV_FILE='{env}'\n__here='{app}/deploy'\n" + _block()
              + '\necho "MINTED=${ENGINE_TOKEN_MINTED:-0}"\n')
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    vals: dict = {}
    for line in env.read_text(encoding="utf-8").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            vals.setdefault(k, []).append(v)
    return vals, out.stdout


def test_a_box_without_an_engine_token_gets_a_fresh_one(tmp_path):
    vals, out = _run(tmp_path, "ORWELL_PORT=7000\n")
    tok, adm = vals["ORWELL_ENGINE_TOKEN"], vals["ORWELL_ENGINE_ADMIN_TOKEN"]
    assert len(tok) == 1 and re.fullmatch(r"[0-9a-f]{64}", tok[0])
    assert tok[0] != adm[0], "drawn fresh, never the admin token's value"
    assert "ORWELL_ENGINE_TOKEN(minted)" in out and "MINTED=1" in out
    assert tok[0] not in out and adm[0] not in out, "a minted secret is never printed"


def test_a_box_with_a_token_or_the_legacy_name_keeps_it(tmp_path):
    vals, out = _run(tmp_path / "a", "ORWELL_ENGINE_TOKEN=keepme\nORWELL_ENGINE_ADMIN_TOKEN=keepadmin\n")
    assert vals["ORWELL_ENGINE_TOKEN"] == ["keepme"] and "MINTED=0" in out
    vals, out = _run(tmp_path / "b", "BBAI_ENGINE_TOKEN=legacy\nORWELL_ENGINE_ADMIN_TOKEN=keepadmin\n")
    assert "ORWELL_ENGINE_TOKEN" not in vals and vals["BBAI_ENGINE_TOKEN"] == ["legacy"] and "MINTED=0" in out


def test_a_second_run_changes_nothing(tmp_path):
    _run(tmp_path, "ORWELL_PORT=7000\n")
    env = tmp_path / "app" / "data" / ".env"
    before = env.read_text(encoding="utf-8")
    script = (f"set -euo pipefail\nAPP_DIR='{tmp_path / 'app'}'\nENV_FILE='{env}'\n__here='{tmp_path / 'app'}/deploy'\n" + _block()
              + '\necho "MINTED=${ENGINE_TOKEN_MINTED:-0}"\n')
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0 and "MINTED=0" in out.stdout and env.read_text(encoding="utf-8") == before


def test_a_mint_restarts_both_services():
    src = UPDATE.read_text(encoding="utf-8")
    scope = src.index('RESTART_SCOPE="$(update_scope_since_restart "$APP_DIR")"')
    assert re.search(r'if \[\[ "\$\{ENGINE_TOKEN_MINTED:-0\}" == 1 \]\]; then RESTART_SCOPE=both; fi', src[scope:scope + 600])

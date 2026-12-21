"""ORW-1536: the lazy per-call imports are paid at import time, not on the first call on the event loop."""
import subprocess
import sys
from pathlib import Path

_FE = Path(__file__).resolve().parents[1]


def _loaded(owner, mods):
    code = (
        "import sys\n"
        f"import {owner}\n"
        f"print(','.join(m for m in {mods!r} if m in sys.modules))\n"
    )
    out = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, %r)\n" % str(_FE) + code],
                         capture_output=True, text=True, cwd=str(_FE), timeout=120)
    assert out.returncode == 0, out.stderr[-800:]
    return set(out.stdout.strip().splitlines()[-1].split(",")) - {""}


def test_engine_client_preloads_its_per_call_modules():
    want = ["src.shadow_extract", "src.orwell_roster_guard", "src.orwell_recent_seasons"]
    assert _loaded("src.orwell_engine", want) == set(want)


def test_llm_core_preloads_its_stream_modules():
    want = ["src.llm_trace", "src.orwell_provider_credit", "src.text_routing"]
    assert _loaded("src.llm_core", want) == set(want)


def test_app_startup_preloads_the_usage_ledger():
    code = (
        "import sys\n"
        "from fastapi.testclient import TestClient\n"
        "import app\n"
        "assert 'src.orwell_token_ledger' not in sys.modules, 'loaded before the startup hook'\n"
        "with TestClient(app.app):\n"
        "    pass\n"
        "print('loaded' if 'src.orwell_token_ledger' in sys.modules else 'missing')\n"
    )
    out = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, %r)\n" % str(_FE) + code],
                         capture_output=True, text=True, cwd=str(_FE), timeout=240)
    assert out.returncode == 0, out.stderr[-800:]
    assert out.stdout.strip().splitlines()[-1] == "loaded"

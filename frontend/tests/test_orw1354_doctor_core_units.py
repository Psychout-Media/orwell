"""ORW-1354 (review of #3580): a failed core unit with a suffix (a socket, an instance) is still "still broken", never an auxiliary "degraded";
in a mixed legacy install a failed unit under the new core name counts as core beside the detected legacy names. Auxiliary units stay auxiliary."""
import os
import subprocess
import textwrap

import pytest

from test_orw1207_doctor_turn_health import _fn, _stub


def _run(tmp_path, listing, engine="orwell-engine", frontend="orwell-frontend"):
    _stub(tmp_path, listing)
    script = textwrap.dedent('''
        info() { :; }
        warn() { :; }
        fail() { fails=$((fails + 1)); }
        fails=0
        ENGINE_SVC=%s; FRONTEND_SVC=%s
        DEGRADED_REASONS=()
        ''' % (engine, frontend)) + _fn("failed_units_check") + "\nfailed_units_check\necho \"fails=$fails reasons=${#DEGRADED_REASONS[@]}\"\n"
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                       env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}"), timeout=30)
    return r.stdout.strip()


@pytest.mark.parametrize("unit", ["orwell-engine.socket", "orwell-engine@1.service", "orwell-frontend@a.service", "orwell-frontend.socket"])
def test_a_suffixed_core_unit_is_core(tmp_path, unit):
    assert _run(tmp_path, f"{unit} loaded failed failed X\n") == "fails=1 reasons=0"


@pytest.mark.parametrize("unit", ["orwell-ops-update.service", "orwell-backup.service", "orwell-engine-backup.service"])
def test_an_auxiliary_unit_stays_auxiliary(tmp_path, unit):
    assert _run(tmp_path, f"{unit} loaded failed failed X\n") == "fails=0 reasons=1"


def test_in_a_mixed_legacy_install_the_new_core_name_is_core(tmp_path):
    assert _run(tmp_path, "orwell-engine.service loaded failed failed X\n", engine="bbai-engine", frontend="bbai-frontend") == "fails=1 reasons=0"

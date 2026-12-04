"""ORW-1460: a signed-out tab (reset, expiry, sign-out elsewhere) stops every game poll on the first 401, goes to the sign-in page once,
and never reports a 401 as a poll failure. The shared fetch guard and the shared failure sink are driven with a fake browser in node."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

FE = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node required")


@pytest.fixture(scope="module")
def out():
    r = subprocess.run(["node", str(FE / "tests" / "js" / "orw1460_signed_out_harness.mjs"), str(FE / "static" / "js")],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_seven_polls_dying_at_once_send_the_tab_to_sign_in_exactly_once(out):
    b = out["burst"]
    assert b["statuses"] == [401] * 7
    assert b["hrefSets"] == 1 and b["href"] == "/login"
    assert b["latched"] and b["flushes"] == 1 and b["notice"]


def test_after_the_first_401_no_poll_reaches_the_network_or_settles(out):
    assert out["afterLatch"] == {"state": "held", "networkCalls": 0}


def test_auth_calls_still_pass_and_a_healthy_or_login_page_is_untouched(out):
    assert out["authPasses"]["networkCalls"] == 1
    assert out["healthy"] == {"status": 200, "latched": False, "calls": 1}
    assert out["onLogin"] == {"latched": False, "href": "/login"}


def test_a_401_is_not_reported_as_a_poll_failure_but_a_real_failure_is(out):
    assert out["report"] == {"after401": 0, "after500": 1, "latchedSilent": 0}


def test_app_installs_the_guard_instead_of_its_own_wrapper():
    app = (FE / "static" / "app.js").read_text()
    assert "installSessionGuard(window)" in app and "const _origFetch = window.fetch" not in app
    assert re.search(r"import \{ installSessionGuard \} from './js/sessionGuard.js'", app)

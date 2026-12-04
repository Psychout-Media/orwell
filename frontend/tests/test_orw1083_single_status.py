"""ORW-1083 (Kevin: "Mention it in the game and in single place"): a provider trip or low balance (1) shows in the game as a banner line, (2) is written to the game's status file, and (3) the poller
that holds the Single place key posts exactly one outcome item per provider and kind per 6 hours. Roles only; no key, host or amount reaches the browser."""
import importlib.util
import json
import os
import stat
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from routes import orwell_routes
from src import orwell_alert_push as ap
from src import orwell_engine
from src import orwell_provider_credit as pc

HERE = os.path.dirname(os.path.abspath(__file__))
POLLER = os.path.join(os.path.dirname(os.path.dirname(HERE)), "deploy", "orwell-single-alerts.py")
BODY = '{"error":{"message":"Insufficient Balance"}}'


@pytest.fixture
def ops(tmp_path, monkeypatch):
    import routes.admin_update_routes as aur
    monkeypatch.setattr(aur, "_ops_dir", lambda: str(tmp_path))
    monkeypatch.delenv(ap.ENV, raising=False)
    pc.reset()
    yield tmp_path
    pc.reset()


def _status(ops):
    return json.load(open(os.path.join(str(ops), ap.STATUS_FILE)))


def test_a_trip_writes_one_status_entry_and_a_repeat_in_the_window_adds_none(ops, monkeypatch):
    import src.log_rings as lr
    monkeypatch.setattr(lr, "record_soft_failure", lambda *a, **k: None)
    for i in range(20):
        pc.note("https://api.role-provider.test/v1/x", 402, BODY, now=100.0 + i)
    doc = _status(ops)
    e = doc["alerts"]["api.role-provider.test:credit-exhausted"]
    assert e["count"] == 1 and e["provider"] == "api.role-provider.test" and "out of credit" in e["text"]
    assert "sk-" not in json.dumps(doc)
    pc.note("api.role-provider.test", 402, BODY, now=100.0 + pc.ALERT_INTERVAL_S + 1)  # the next window: one more entry count, same key
    assert _status(ops)["alerts"]["api.role-provider.test:credit-exhausted"]["count"] == 2


def test_the_game_banner_flag_is_a_bare_true_only_while_a_provider_is_tripped(ops, monkeypatch):
    import src.log_rings as lr
    monkeypatch.setattr(lr, "record_soft_failure", lambda *a, **k: None)

    async def detail(*a, **k):
        return {"ok": True}
    monkeypatch.setattr(orwell_engine, "engine_health_detail", detail)
    monkeypatch.setattr(orwell_routes, "_current_user", lambda request: "role-p")
    app = FastAPI()
    app.include_router(orwell_routes.setup_orwell_routes())
    c = TestClient(app)
    assert not c.get("/api/orwell/health").json().get("providerAlert")
    pc.note("https://api.role-provider.test/v1/x", 402, BODY, now=100.0)
    body = c.get("/api/orwell/health").json()
    assert body.get("providerAlert") is True and "role-provider" not in json.dumps(body)


def test_the_banner_script_shows_a_provider_line_after_the_outage_and_error_cases():
    src = open(os.path.join(os.path.dirname(HERE), "static", "js", "orwellEngineStatus.js"), encoding="utf-8").read()
    assert "d.providerAlert" in src and "_PROVIDER_TITLE" in src
    assert src.index("d.providerAlert") > src.index("d.integrityRefusal")  # an outage or a failed call still wins


def _poller():
    spec = importlib.util.spec_from_file_location("orwell_single_alerts", POLLER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_poller_posts_one_item_per_provider_per_six_hours(tmp_path, monkeypatch):
    mod = _poller()
    status = tmp_path / "status.json"
    posts = tmp_path / "posts.log"
    tool = tmp_path / "ask-single.py"
    tool.write_text("import sys\nopen(%r, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n" % str(posts))
    monkeypatch.setenv("ORWELL_ALERTS_SOURCE_CMD", f"cat {status}")
    monkeypatch.setenv("ORWELL_ASK_SINGLE", str(tool))
    monkeypatch.setenv("ORWELL_ALERTS_STATE", str(tmp_path / "state.json"))

    def write(last_at, text="text provider role.test is out of credit (HTTP 402). Calls to it are paused; top up the account."):
        status.write_text(json.dumps({"alerts": {"role.test:credit-exhausted": {"provider": "role.test", "kind": "credit-exhausted", "text": text, "firstAt": 1, "lastAt": last_at, "count": 1}}}))

    clock = {"t": 1_000_000.0}
    monkeypatch.setattr(mod.time, "time", lambda: clock["t"])
    write(int(clock["t"]))
    assert mod.main() == 0
    assert len(posts.read_text().splitlines()) == 1 and "--kind outcome" in posts.read_text() and "--card ORW-1083" in posts.read_text()
    assert mod.main() == 0 and len(posts.read_text().splitlines()) == 1          # nothing new: no second post
    clock["t"] += 3600
    write(int(clock["t"]))                                                       # the game raised it again, but inside 6 h
    assert mod.main() == 0 and len(posts.read_text().splitlines()) == 1
    clock["t"] += mod.WINDOW_S
    write(int(clock["t"]))                                                       # raised again after 6 h
    assert mod.main() == 0 and len(posts.read_text().splitlines()) == 2


def test_the_poller_says_when_it_cannot_read_the_game(tmp_path, monkeypatch, capsys):
    mod = _poller()
    monkeypatch.setenv("ORWELL_ALERTS_SOURCE_CMD", "false")
    monkeypatch.setenv("ORWELL_ALERTS_STATE", str(tmp_path / "state.json"))
    assert mod.main() == 2
    monkeypatch.delenv("ORWELL_ALERTS_SOURCE_CMD")
    assert mod.main() == 2

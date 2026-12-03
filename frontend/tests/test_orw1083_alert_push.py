"""ORW-1083 - a provider trip (HTTP 402) and a low balance each send exactly one push; a repeat inside 6 h sends none; no URL = no push; no key value in the text."""
import asyncio
import importlib

import pytest

push = importlib.import_module("src.orwell_alert_push")
pc = importlib.import_module("src.orwell_provider_credit")
pb = importlib.import_module("src.orwell_provider_balance")
log_rings = importlib.import_module("src.log_rings")
BODY = '{"error":{"message":"Insufficient Balance"}}'


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    pc.reset()
    pb.reset()
    monkeypatch.setattr(log_rings, "record_soft_failure", lambda *a, **k: None)
    yield
    pc.reset()
    pb.reset()


@pytest.fixture
def sent(monkeypatch):
    seen = []
    monkeypatch.setenv(push.ENV, "https://push.example.invalid/topic")
    monkeypatch.setattr(push, "_post", lambda url, text: seen.append((url, text)))
    monkeypatch.setattr(push.threading, "Thread", lambda target, args, **k: type("T", (), {"start": lambda self: target(*args)})())
    return seen


def test_a_402_trip_pushes_once_and_repeats_inside_the_window_push_none(sent):
    for i in range(30):
        pc.note("https://api.example-provider.test/v1/x", 402, BODY, now=100.0 + i)
    assert len(sent) == 1 and "api.example-provider.test" in sent[0][1]
    pc.note("api.example-provider.test", 402, BODY, now=100.0 + pc.ALERT_INTERVAL_S + 1)
    assert len(sent) == 2


def test_a_low_balance_pushes_once_per_window_and_never_carries_the_key(sent):
    keys = {"deepseek": "sk-secret-value-123"}
    get = lambda url, key: asyncio.sleep(0, result=(200, {"is_available": True, "balance_infos": [{"currency": "USD", "total_balance": "1.50"}]}))
    asyncio.run(pb.check_once(now=1000.0, get=get, keys=keys))
    asyncio.run(pb.check_once(now=1000.0 + 3700, get=get, keys=keys))
    assert len(sent) == 1
    assert "sk-secret" not in sent[0][1] and "$1.50" in sent[0][1]


def test_no_url_means_no_push(monkeypatch):
    monkeypatch.delenv(push.ENV, raising=False)
    assert push.push("x") is False
    monkeypatch.setenv(push.ENV, "file:///etc/passwd")
    assert push.push("x") is False

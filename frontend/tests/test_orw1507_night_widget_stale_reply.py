"""ORW-1507: the night widget never paints a stale state over a newer one.

The widget refreshes on its poll timer and on every `orwell:gamechanged`, so two `/api/orwell/state` reads can be in flight at once. It
used to paint whichever reply arrived LAST: a slow evening reply landing after the night reply put the evening house (everyone awake)
back on screen (the fe-unit 8-worker run of #3880 caught it as test_orw383 reading "Evening" for the night snapshot). Here the first
reply is held back until the second has been answered and painted, then released; the widget must keep showing the night.
Real front-end, stubbed state route, role-placeholder names, no engine, no network.
"""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

FRONTEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


from _ports import free_port as _free_port  # ORW-1606: a held port, not a probe that is closed before the child binds


def _boot(env, port):
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(port)], cwd=FRONTEND, env=env,
                            stdout=open(f"/tmp/fe-1507-{port}.log", "w"), stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    for _ in range(600):
        if proc.poll() is not None:
            raise RuntimeError(f"uvicorn exited early; see /tmp/fe-1507-{port}.log")
        try:
            urllib.request.urlopen(base + "/openapi.json", timeout=2); return proc, base
        except Exception:
            time.sleep(0.2)
    proc.terminate(); raise RuntimeError("server never ready")


def _nm(*names):
    return [{"id": f"npc:{i}", "name": n} for i, n in enumerate(names)]


EVENING = {"started": True, "timeOfDay": "evening", "dayNumber": 1, "awake": _nm("NpcA Houseguest", "NpcB Houseguest", "NpcC Houseguest"), "asleep": []}
NIGHT = {"started": True, "timeOfDay": "night", "dayNumber": 1, "awake": _nm("NpcA Houseguest", "NpcB Houseguest"), "asleep": _nm("NpcC Houseguest")}
WIDGET = "() => (document.getElementById('orwell-night') || {}).innerText || ''"


def test_a_slow_older_reply_never_paints_over_the_newer_state():
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        pytest.skip("playwright not installed")
    env = dict(os.environ); env.setdefault("AUTH_ENABLED", "false"); env.setdefault("ORWELL_GAME_BUILD", "1")
    port = _free_port(); proc = None
    try:
        proc, base = _boot(env, port)
        with sync_playwright() as pw:
            try:
                br = pw.chromium.launch()
            except Exception as e:
                pytest.skip(f"chromium unavailable: {e}")
            pg = br.new_page()
            mode = {"held": False, "state": EVENING}
            held = []

            def on_state(route):
                if mode["held"] and not held:
                    held.append(route)          # the slow reply: answered later, with the state it was asked in
                    return
                route.fulfill(status=200, content_type="application/json", body=json.dumps(mode["state"]))

            pg.route("**/api/orwell/state", on_state)
            pg.goto(base + "/", wait_until="load", timeout=30000)
            pg.wait_for_function(f"() => ({WIDGET})().includes('Evening')", timeout=30000)
            mode["held"] = True
            pg.evaluate("() => window.dispatchEvent(new CustomEvent('orwell:gamechanged'))")    # read 1: held (evening)
            pg.wait_for_function("() => true")
            deadline = time.time() + 15
            while not held and time.time() < deadline:
                pg.wait_for_timeout(50)
            assert held, "the first state read never arrived"
            mode["state"] = NIGHT
            pg.evaluate("() => window.dispatchEvent(new CustomEvent('orwell:gamechanged'))")    # read 2: answered at once (night)
            pg.wait_for_function(f"() => ({WIDGET})().includes('Night')", timeout=15000)
            held[0].fulfill(status=200, content_type="application/json", body=json.dumps(EVENING))  # the stale reply lands last
            pg.wait_for_timeout(800)
            shown = pg.evaluate(WIDGET)
            br.close()
    finally:
        if proc is not None:
            proc.terminate()
            try: proc.wait(timeout=10)
            except Exception: proc.kill()
    assert "Night" in shown and "Evening" not in shown, shown           # the newer state stays painted
    assert "NpcC" not in shown and "NpcA" in shown and "NpcB" in shown, shown  # night: only the two still up

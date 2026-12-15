"""ORW-1594: one stalled disk write must not freeze the front end.

Dev 12-10 (the front end's own loop-lag guard, frames only): the event loop was held 277 s by a sync DB write in `save_assistant_response`, and 10 to 135 s at a time by
`orwell_sync_ledger.turn_open` reached from the background portrait / card-repair ticks; `turn_open` does no I/O, it waited on the ledger's `_LOCK` while another thread
rewrote the ledger FILE under that same lock on a starved disk. Small ones: the per-user prefs file read on every turn (`get_user_setting`).

Here each slow write is made to stall on purpose (held on an event, any disk), and what the loop needs must still answer at once. No model, no engine. Roles only.
"""
import asyncio
import json
import os
import re
import threading
import time

FE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAST_S = 0.25


def _read(*p):
    with open(os.path.join(FE, *p), encoding="utf-8") as f:
        return f.read()


def test_turn_open_answers_while_the_ledger_file_write_is_stalled(monkeypatch, tmp_path):
    from src import orwell_sync_ledger as led
    monkeypatch.setattr(led, "LEDGER_PATH", tmp_path / "sync_ledger.json")
    entered, release = threading.Event(), threading.Event()
    real_write = led.atomic_write_json

    def stalled_write(path, data, **kw):
        entered.set()
        release.wait(10)                      # a starved disk: the write sits here until the test lets it go
        return real_write(path, data, **kw)
    monkeypatch.setattr(led, "atomic_write_json", stalled_write)
    tok = led.begin_turn("orw1594-a")
    writer = threading.Thread(target=led.record_unledgered_turn, args=("orw1594-b",), daemon=True)
    writer.start()
    try:
        assert entered.wait(5), "the ledger write never started"
        t0 = time.monotonic()
        open_now = led.turn_open("orw1594-a")   # what the background ticks ask on the event loop
        waited = time.monotonic() - t0
        assert open_now is True
        assert waited < FAST_S, f"turn_open waited {waited * 1000:.0f} ms behind a stalled ledger write"
    finally:
        release.set()
        writer.join(10)
        led.end_turn("orw1594-a", tok)
    assert led.unledgered_count("orw1594-b") >= 1
    rows = json.loads((tmp_path / "sync_ledger.json").read_text())
    assert rows, "the stalled row was still written once the disk came back"


def test_no_ledger_file_io_runs_under_the_in_memory_lock():
    src = _read("src", "orwell_sync_ledger.py").split("\n")
    stack, bad = [], []
    for i, line in enumerate(src, 1):
        ind = len(line) - len(line.lstrip())
        stack = [(d, n) for d, n in stack if ind > d or not line.strip()]
        m = re.match(r"\s*with (_LOCK|_FILE_LOCK):", line)
        if m:
            stack.append((ind, m.group(1)))
        code = line.split("#", 1)[0]
        if ("_load()" in code or "atomic_write_json(" in code) and "def _load" not in code and "import" not in code:
            if any(n == "_LOCK" for _, n in stack) or not any(n == "_FILE_LOCK" for _, n in stack):
                bad.append(f"{i}: {line.strip()[:80]}")
    assert not bad, "ledger file I/O outside _FILE_LOCK or under _LOCK:\n" + "\n".join(bad)


def test_the_chat_db_writes_run_in_a_thread():
    routes = _read("routes", "chat_routes.py")
    assert routes.count("await asyncio.to_thread(save_assistant_response,") == 2
    assert not re.search(r"(?<!to_thread\()\bsave_assistant_response\(\s*\n\s*sess,", routes)
    helpers = _read("routes", "chat_helpers.py")
    assert "await asyncio.to_thread(add_user_message, sess, chat_handler, preprocessed," in helpers
    assert not re.search(r"^\s+add_user_message\(sess, chat_handler", helpers, re.M)


def test_a_stalled_save_in_a_thread_leaves_the_loop_free():
    from routes import chat_helpers as ch
    entered, release = threading.Event(), threading.Event()

    class StalledSession:
        history = []
        model = ""

        def add_message(self, m):
            entered.set()
            release.wait(10)                  # the DB commit on a starved disk
            self.history.append(m)

    class Manager:
        def save_sessions(self):
            pass

    async def run():
        save = asyncio.ensure_future(asyncio.to_thread(ch.save_assistant_response, StalledSession(), Manager(), "s1", "a reply", None, incognito=True))
        while not entered.is_set():
            await asyncio.sleep(0.01)
        t0 = time.monotonic()
        await asyncio.sleep(0.05)             # other requests (/health, the WebSocket) get the loop
        ticked = time.monotonic() - t0
        release.set()
        await save
        return ticked
    ticked = asyncio.run(run())
    assert ticked < FAST_S


def test_prefs_are_read_from_disk_once_while_the_file_is_unchanged(monkeypatch, tmp_path):
    from routes import prefs_routes as pr
    path = tmp_path / "user_prefs.json"
    monkeypatch.setattr(pr, "PREFS_FILE", str(path))
    pr._save_for_user("player-a", {"game_narration_model": "m1"})
    opens = []
    real_open = open

    def counting_open(p, *a, **k):
        if str(p) == str(path):
            opens.append(p)
        return real_open(p, *a, **k)
    monkeypatch.setattr("builtins.open", counting_open)
    for _ in range(5):
        assert pr._load_for_user("player-a") == {"game_narration_model": "m1"}
    assert len(opens) <= 1, f"the prefs file was read {len(opens)} times while unchanged"
    pr._load_for_user("player-a")["game_narration_model"] = "changed by a caller"
    assert pr._load_for_user("player-a") == {"game_narration_model": "m1"}, "a caller's edit leaked into the cache"
    pr._save_for_user("player-a", {"game_narration_model": "m2"})
    assert pr._load_for_user("player-a") == {"game_narration_model": "m2"}
    path.write_text(json.dumps({"_users": {"player-a": {"game_narration_model": "outside-writer"}}}))
    assert pr._load_for_user("player-a") == {"game_narration_model": "outside-writer"}, "a change by another writer was not seen"
    path.unlink()
    assert pr._load_for_user("player-a") == {}

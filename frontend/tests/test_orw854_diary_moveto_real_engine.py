"""ORW-854 real-path pin: the model's moveTo into the Diary Room is refused at the FE tool boundary against a REAL engine (the built bundle) holding a game reached by PLAYING
(createCharacter, the premiere entrances, the first night, the morning after), not a hand-set state and not a stubbed `move_to`. The player stays where they were; the player's own
words take them in; an ordinary room still moves them. Roles only. Skips cleanly when the engine bundle is not built (`npm run build`)."""
import asyncio
import importlib
import json
import os
import subprocess
import tempfile
import urllib.request

import pytest

pytestmark = pytest.mark.browser  # a real-stack file (the built engine): the browser lane builds `dist/` and allows no skip; fe-unit builds none and its skip ceiling is 0

importlib.import_module("src.agent_tools")  # prime the agent_tools <-> tool_schemas cycle
import src.orwell_engine as oe  # noqa: E402
import src.tool_execution as te  # noqa: E402
import src.tool_implementations as ti  # noqa: E402
from _ports import boot_server  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DIST = os.path.join(REPO, "dist", "main.js")


def _run(c):
    return asyncio.new_event_loop().run_until_complete(c)


class _Block:
    def __init__(self, tool_type, content):
        self.tool_type = tool_type
        self.content = content


def _call(base, name, args=None):
    req = urllib.request.Request(base + "/player/call", data=json.dumps({"name": name, "args": args or {}}).encode(), method="POST",
                                 headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        out = json.loads(r.read() or b"{}")
    assert "result" in out, f"{name} -> {out}"
    return out["result"]


@pytest.fixture(scope="module")
def played_engine():
    if not os.path.isfile(DIST):
        pytest.skip("engine bundle missing - run `npm run build` at the repo root")
    data = tempfile.mkdtemp(prefix="orw854-engine-")

    def _spawn(port):
        env = dict(os.environ, ORWELL_DATA_DIR=data, ORWELL_ENGINE_PORT=str(port))
        log = os.path.join(data, f"engine-{port}.log")
        return subprocess.Popen(["node", DIST], cwd=REPO, env=env, stdout=open(log, "w"), stderr=subprocess.STDOUT), log

    proc, base = boot_server(_spawn, ready_path="/player/tools", budget_s=60)
    try:
        _call(base, "createCharacter", {"playerName": "The Player", "seed": 7})
        n = [0]

        def say():
            n[0] += 1
            _call(base, "noteMessage", {"messageId": f"p854-{n[0]}"})

        say()
        for _ in range(80):  # the premiere entrances, one release each
            ent = (_call(base, "premiereIntros") or {}).get("entrance")
            if not ent or ent.get("stage") == "done":
                break
            _call(base, "advanceGame")
        for _ in range(400):  # the premiere night, five in-game minutes a message, to midnight
            say()
            if (_call(base, "getGameState").get("clockLabel") or "").startswith("12:") and "am" in _call(base, "getGameState")["clockLabel"]:
                break
        for _ in range(3):
            _call(base, "advanceGame")
        _call(base, "turnIn")
        say()  # the morning after: Day 2, the house awake
        assert _call(base, "getGameState").get("dayNumber") == 2
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()


@pytest.fixture
def live(played_engine, monkeypatch):
    monkeypatch.setattr(oe, "ENGINE_URL", played_engine)
    monkeypatch.setattr(ti, "_note_narrator_view", lambda *a, **k: None)
    _call(played_engine, "moveTo", {"room": "great-room"})  # a known standing place for each case
    return played_engine


def _model_moves(room, player_words):
    tok = ti.PLAYER_TURN_TEXT.set(player_words)
    try:
        return _run(te.execute_tool_block(_Block("moveTo", json.dumps({"room": room})), owner=None))
    finally:
        ti.PLAYER_TURN_TEXT.reset(tok)


def _room(base):
    return (_call(base, "whereabouts") or {}).get("room")


@pytest.mark.parametrize("room", ["diary-room", "Diary Room", "the diary room", "diary", "DR"])
def test_the_models_move_into_the_diary_room_is_refused_and_the_player_stays(live, room):
    before = _room(live)
    assert before and before != "diary-room"
    beat_before = _call(live, "getGameState").get("beatSeq")
    desc, res = _model_moves(room, "what did everyone vote last night?")
    out = json.loads(res["output"])
    assert desc == "moveTo" and out["moved"] is False and out["moveRefused"]["reason"] == "diary-room-not-asked"
    assert _room(live) == before, "the engine moved the player into the Diary Room on the model's own call"
    assert _call(live, "getGameState").get("beatSeq") == beat_before, "a refused move still committed a beat"


def test_the_players_own_words_take_them_into_the_diary_room(live):
    _desc, res = _model_moves("diary-room", "I'm heading to the diary room to vent")
    assert res["exit_code"] == 0 and "moveRefused" not in res["output"]
    assert _room(live) == "diary-room"


def test_an_ordinary_room_still_moves_the_player(live):
    _desc, res = _model_moves("kitchen", "grab a snack")
    assert "moveRefused" not in res["output"]
    assert _room(live) == "kitchen"

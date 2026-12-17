"""ORW-1290 criterion 3: across many seeded random readings, ONE message never commits two moves, and the reading never commits alongside an old move slot. Seeded fixed-loop property test (repo convention). Roles only."""
import asyncio
import importlib
import json
import random

import pytest

importlib.import_module("src.agent_tools")
rd = importlib.import_module("src.reading_dispose")
af = importlib.import_module("src.act_first")
pm = importlib.import_module("src.orwell_player_move")
ti = importlib.import_module("src.tool_implementations")

ROSTER = {"hg1": "Alpha Stone", "hg2": "Bravo Reed", "hg3": "Charlie Vale"}
ROOMS = ["kitchen", "living-room", "bedroom-a", "backyard", "hoh-room"]
KINDS = ["move", "talk", "ask", "pitch", "promise", "listen-in", "interrupt", "advance", "other", "search", "bed", "call-over", "confront", "accuse-tie", "confide", "expose", "trade", "bogus"]


def _prop(rng):
    ids = rng.sample(sorted(ROSTER), rng.choice([0, 0, 1, 1, 2]))
    return {"kind": rng.choice(KINDS), "targets": {"ids": ids, "room": rng.choice(ROOMS + [None])}, "words": "x", "pressed": []}


def _readings(n=400):
    rng = random.Random(1290)
    return [[_prop(rng) for _ in range(rng.randint(1, 4))] for _ in range(n)]


def test_acts_from_never_returns_two_movement_acts():
    for props in _readings():
        acts = rd.acts_from(props, roster=ROSTER, here="living-room")
        if acts is None:
            continue
        # ORW-1520: asking several houseguests to ONE room is one walk of the player's
        assert len({("walk", a[1]["room"]) if a[0] == "escort" else (a[0], str(a[1])) for a in acts if a[0] in rd.MOVEMENT_ACTS}) <= 1, props


class Eng:
    def __init__(self):
        self.commits = []

    async def game_status(self, user=None):
        return {"pending": {}, "timeOfDay": "afternoon", "started": True}

    async def whereabouts(self, user=None, **k):
        return {"room": "living-room"}

    async def get_game_state(self, user=None, **k):
        return {"started": True, "house": [{"id": i, "name": n, "status": "active"} for i, n in ROSTER.items()]}

    async def ask_to_talk_alone(self, hid, dest, private, user=None, **k):
        self.commits.append(("ask", hid))
        return {"outcome": "accepted"}

    async def resolve_player_move(self, text, key=None, user=None, previous_reply=None, skip=None, max_legs=None, bed=None, **_kw):
        if not skip or skip != ["move", "bed"]:  # the one text-resolver pass that carries move/bed OFF is not a move commit; a search / bed commit is
            self.commits.append(("resolve", text))
        return {"playerMove": None, "whereabouts": {}, "search": {"target": "x", "outcome": "found", "legs": [1]}}


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    monkeypatch.setenv("ORWELL_READING_CALL", "1")
    pm._DECIDED.discard("u")
    af.take_stash("u")


def test_one_message_commits_at_most_one_movement_through_the_whole_dispose(monkeypatch):
    moved = []

    async def fake_move(content, owner=None):
        moved.append(json.loads(content)["room"])
        return {"output": json.dumps({"room": json.loads(content)["room"]}), "exit_code": 0}
    monkeypatch.setattr(ti, "do_move_to", fake_move)
    monkeypatch.setattr(af, "put_commit_memo", lambda *a, **k: None)
    owned = 0
    for i, props in enumerate(_readings(150)):
        moved.clear()
        eng = Eng()
        res = {"proposals": props, "outcome": "read", "latencyMs": 1.0}
        got = asyncio.run(rd.dispose_before_narrator("t", "u", f"m{i}", engine=eng, reading=res))
        af.take_stash("u")
        pm._DECIDED.discard("u")
        asks = [c[1] for c in eng.commits if c[0] == "ask"]
        resolves = len([c for c in eng.commits if c[0] == "resolve"])
        assert len(moved) <= 1 and len(set(asks)) == len(asks), (props, moved, eng.commits)  # one walk of the player's; nobody is asked twice
        assert resolves == 0 or not (asks or moved), (props, moved, eng.commits)  # an escort is ONE act; nothing else rides with it
        assert resolves + len(moved) <= 1, (props, moved, eng.commits)
        if not got:
            assert not moved and not eng.commits, ("the old paths own a message the reading did not dispose", props)
        else:
            owned += 1
    assert owned > 0


def test_the_turn_route_runs_no_old_move_slot_for_a_message_the_reading_owns():
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[1] / "routes" / "chat_helpers.py").read_text()
    assert "_escort = None if _reading_owned else await escort_before_narrator(" in src
    chain = src[src.index("if _reading_owned:\n                pass"):]
    chain = chain[:chain.index("apply_escort(user, _escort, client_msg_id)")]
    assert chain.count("elif") == 2 and "act_first_before_narrator" in chain  # private talk, act-first (ORW-1650: the follow slot is gone): all behind the reading's own branch (ORW-1300: no separate gates-off branch)


def test_no_gates_switch_remains_between_the_turn_route_and_act_first():
    """ORW-1300 (TC-3.12): the old `reading_decides_acts` switch and act-first's `gates` flag are gone; there is one act-first path."""
    import inspect
    import pathlib
    from src import act_first as af
    from src import reading_turn as rt
    from src import orwell_player_move as pm
    assert not hasattr(rt, "reading_decides_acts")
    assert "gates" not in inspect.signature(af.decide).parameters and "gates" not in inspect.signature(pm.act_first_before_narrator).parameters
    src = (pathlib.Path(__file__).resolve().parents[1] / "routes" / "chat_helpers.py").read_text()
    assert "reading_decides_acts" not in src and "gates=False" not in src

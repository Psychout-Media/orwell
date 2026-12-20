"""ORW-1081 follow-up: the pre-playtest smoke on the FRONT-END turn path with act-first ON, fed by a narrator that misbehaves the way live play did on 2026-11-28.

Real engine (dist/main.js) + the real FE turn route + the scripted OpenAI-compatible stub as the model. The player ONLY TALKS: casting is done, then arrivals, the champagne circle, the first night and day 2.
The engine-only half is `tests/realpath/premiereSmoke1081.test.ts`; `npm run test:smoke:premiere` runs both (the job to run before a production reset).
Replies are invented (no recorded player or cast text). The misbehaviours: every circle reply voices EVERY toast; a houseguest recites their introduction after the circle closed; a houseguest who is not in the room
speaks; the act-first round answers noAction to a themed room name and to a bed claim, and the narrator calls nothing; the narrator walks the player off unasked (once a known gap under a strict xfail; ORW-1578's fix, #4190, made it pass and the marker was removed).
Needs the built engine bundle (`npm run build`)."""
from __future__ import annotations

import json

import pytest

from src.speaker_turns import malformed
from test_m0_3_midgen_join import STUB
from test_orw1144_act_first_real_loop import _engine_u, _new_game, _session, stack_af  # noqa: F401 - the act-first-on stack fixture
from _ws_turn_driver import ws_turn

pytestmark = pytest.mark.browser

NOACTION = [{"name": "noAction", "args": {}}]


def _turn(house, text, reply, *, act=None, tool=None, reading=None):
    """One player message. `reply` is what the narrator says on every round; `reading` is the turn's reading (a list of proposals; default plain talk; False = the reading fails). ORW-1649: act-first takes its acts from that reading on a read turn (no model round of its own); `act` scripts the forced round, used only when the reading failed; `tool` is a lever the narrator calls first."""
    STUB.script.clear()
    STUB.forced_script.clear()
    STUB.reading_script.clear()
    proposals = reading if reading is not None else [{"kind": "talk", "targets": {"ids": []}, "words": text, "pressed": []}]
    if reading is not False:  # reading=False: the reading call fails (no scripted answer), so act-first falls back to its own forced round (`act`)
        STUB.reading_script.append({"proposals": proposals})  # the reading succeeds: plain talk (a FAILED one is ORW-1553: the storyteller's move then stands)
    if act is not None:
        STUB.forced_script.append({"tool_calls": act})
    if tool is not None:
        STUB.script.append({"tool_calls": [tool]})
    STUB.script.extend([{"deltas": [reply], "delay": 0}] * 4)
    house["n"] += 1
    res = ws_turn(house["stack"]["fe"], house["sid"], text, timeout=120, client_msg_id=f"orw1081-{house['n']}", headers=house["stack"]["auth"])
    assert res["done"] and res["saved"], f"no completed reply to message {house['n']}"
    return res["text"]


def _read(house, tool):
    return _engine_u(house["stack"], tool) or {}


@pytest.fixture(scope="module", autouse=True)
def _leave_the_shared_stub_empty():
    """The stub model is shared by every real-stack test in the process: replies this file scripted and never used would be spoken to the next file's players."""
    yield
    STUB.script.clear()
    STUB.forced_script.clear()
    STUB.reading_script.clear()
    STUB.requests.clear()


@pytest.fixture(scope="module")
def house(stack_af):  # noqa: F811
    """A season played from the front door to the closed champagne circle by talking only, under a narrator that voices the whole circle in every reply."""
    _new_game(stack_af)
    h = {"stack": stack_af, "sid": _session(stack_af, "orw1081"), "n": 0, "circle": []}
    cast = _read(h, "getGameState")["house"]
    h["cast"] = cast
    overrun = "\n\n".join(f'@[{c["name"]}] — "Here is to a good summer, from {c["name"]}."' for c in cast)
    for _ in range(90):
        _turn(h, "Good to meet you all.", overrun)
        entrance = _read(h, "premiereIntros").get("entrance") or {}
        if entrance.get("stage") == "toast":
            h["circle"].append((entrance.get("toastRemaining"), [bool(s.get("isPlayer")) for s in entrance.get("speakers") or []]))
        if entrance.get("stage") == "done":
            return h
    pytest.fail("talking alone never closed the champagne circle")


def test_talking_only_premiere_to_day_two_under_a_misbehaving_narrator(house):
    # The circle: the engine released at most one toast a message however many the reply voiced, and the player's own slot was released alone.
    remaining = [r for r, _ in house["circle"]]
    assert remaining and all(0 <= a - b <= 1 for a, b in zip(remaining, remaining[1:])), f"toasts released per message: {remaining}"
    assert any(who == [True] for _, who in house["circle"]), "the player's own slot was never released on its own"
    assert not _read(house, "getGameState")["premiere"]["remaining"], "a houseguest was never introduced"

    # A houseguest recites their introduction again: the next turn's narrator is told to stop.
    present = _read(house, "whereabouts")["present"]
    who = present[0]["name"]
    again = f'@[{who}] — "{who}. Dayton, Ohio." They tip a glass. "I run a food truck back home."'
    _turn(house, "So what is everyone thinking?", again)
    seen = len(STUB.requests)
    _turn(house, "Go on.", "The room hums along.")
    assert "STOP RE-INTRODUCING" in json.dumps(STUB.requests[seen:]), "a repeated introduction went uncorrected"

    # A houseguest who is not here speaks: their line goes whole, no headless quote is left behind.
    for _ in range(40):
        here = {p["name"] for p in _read(house, "whereabouts")["present"]}
        away = [c["name"] for c in house["cast"] if c["name"] not in here]
        if away and here:
            break
        _turn(house, "Take your time.", "The room hums along.")
    assert away and here, "the house never split up"
    shown = _turn(house, "Anyone else got a story?", f'@[{away[0]}] — "I never trusted a soul." They lean on the counter. "Not once."\n\nThe room hums along.')
    assert "never trusted" not in shown and "Not once" not in shown, f"an absent houseguest spoke: {shown!r}"
    assert not malformed(shown), (malformed(shown), shown)

    # Talking moves nobody.
    room = _read(house, "whereabouts")["room"]
    _turn(house, "This is a lovely place.", "Heads nod all round.", act=NOACTION)
    assert _read(house, "whereabouts")["room"] == room, "the player moved without asking"

    # A themed room name the turn's reading proposes a move for (ORW-1300: no plain-words floor commits it when the model says noAction; the model, or the reading by meaning, decides), with a narrator that calls nothing: the player goes there, and a bed claimed there lands.
    themed = (_read(house, "whereabouts").get("roomNames") or {}).get("bedroom-c")
    assert themed, "this season has no themed bedroom name"
    _turn(house, f"Let's check out {themed}.", "You set off.", reading=[{"kind": "move", "targets": {"ids": [], "room": "bedroom-c"}, "words": f"check out {themed}", "pressed": []}])
    assert _read(house, "whereabouts")["room"] == "bedroom-c", "the player said where they were going and stayed put"
    # ORW-1651: the reading has a claim-bed kind, so a read turn claims the bed: the reading names the bedroom the player is in
    _turn(house, "I'll grab a bed in here.", "You drop your bag.", reading=[{"kind": "claim-bed", "targets": {"ids": [], "room": "bedroom-c"}, "words": "grab a bed in here", "pressed": []}])
    assert _read(house, "whereabouts").get("playerBedRoom") == "bedroom-c", "the player's bed claim did not land"

    # The first night ends because the player says so.
    _turn(house, "I go to bed.", "The lights go down.", reading=[{"kind": "bed", "targets": {"ids": []}, "words": "go to bed", "pressed": []}])
    assert _read(house, "getGameState").get("dayNumber") == 2, "the game never reached day 2"


def test_a_narrator_that_walks_the_player_off_unasked_does_not_move_them(house):
    room = _read(house, "whereabouts")["room"]
    other = "kitchen" if room != "kitchen" else "backyard"
    _turn(house, "So how is everyone feeling?", "You wander off.", act=NOACTION, tool={"name": "moveTo", "args": {"room": other}})
    assert _read(house, "whereabouts")["room"] == room
    # and a move the player did say lands when the turn's reading names it (ORW-1300: the engine reads no move from the words)
    _turn(house, f"I head to the {other}.", "Off you go.", act=NOACTION, reading=[{"kind": "move", "targets": {"ids": [], "room": other}, "words": f"head to the {other}", "pressed": []}])
    assert _read(house, "whereabouts")["room"] == other

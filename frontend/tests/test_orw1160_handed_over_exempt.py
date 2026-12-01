"""ORW-1160 review: the brief tells the narrator to voice every exit and entrance since the last brief, a longer window than the player's send. The presence wall must not treat a sentence that voices one of
those as a phantom placement (same handed-over list as the brief), and the delivery point tells the engine which reply reached the player. Roles only."""
import asyncio
import importlib

ch = importlib.import_module("routes.chat_helpers")
orwell_engine = importlib.import_module("src.orwell_engine")
sb = importlib.import_module("src.orwell_show_brief")


def _run(c):
    return asyncio.get_event_loop().run_until_complete(c)


STATE = {
    "whereabouts": {
        "room": "kitchen",
        "present": [{"id": "npc:1", "name": "Alice Hart"}],
        "nearby": [{"room": "backyard", "present": [{"id": "npc:3", "name": "Cleo Park"}]}],
    },
    "house": [{"name": "Alice Hart", "status": "active"}, {"name": "Cleo Park", "status": "active"}],
}
TEXT = "Cleo leans on the counter, says, \"I'm out of here,\" and strides off. Alice shrugs."


def _wall(monkeypatch, user):
    async def fake_state(user=None, **k):
        return STATE
    monkeypatch.setattr(orwell_engine, "get_game_state", fake_state)
    return _run(ch.screen_presence_wall(user, TEXT))


def _serve(user, handed):
    sb.stash("s-" + user, {"showBrief": {"text": "brief", "seen": None, **({"handedOver": handed} if handed else {})}})
    sb.pop("s-" + user, user=user)


def test_an_exit_the_brief_handed_over_is_not_a_phantom(monkeypatch):
    _serve("u1160a", {"left": ["Cleo Park"], "arrived": []})
    assert _wall(monkeypatch, "u1160a") == TEXT


def test_the_same_sentence_without_a_handed_over_name_is_still_caught(monkeypatch):
    _serve("u1160b", None)
    out = _wall(monkeypatch, "u1160b")
    assert "Cleo" not in out and "Alice shrugs" in out


def test_the_next_brief_replaces_the_list(monkeypatch):
    _serve("u1160c", {"left": ["Cleo Park"], "arrived": []})
    _serve("u1160c", None)
    assert sb.handed_over("u1160c") == {"left": [], "arrived": []}


def test_delivery_point_tells_the_engine_the_delivered_text(monkeypatch):
    seen = []

    async def fake_delivered(text, user=None):
        seen.append((user, text))
        return {"shown": 1}
    monkeypatch.setattr(orwell_engine, "note_reply_delivered", fake_delivered)
    _run(ch.note_reply_delivered("u1160d", "Cleo heads out."))
    assert seen == [("u1160d", "Cleo heads out.")]


def test_delivery_point_never_raises_when_the_engine_does(monkeypatch):
    async def boom(text, user=None):
        raise RuntimeError("engine down")
    monkeypatch.setattr(orwell_engine, "note_reply_delivered", boom)
    _run(ch.note_reply_delivered("u1160e", "Cleo heads out."))


# ---- fourth round: the exemption covers only the direction handed over, and never outlives its turn ----
STATE2 = {
    "whereabouts": {
        "room": "kitchen",
        "present": [{"id": "npc:1", "name": "Alice Hart"}],
        "nearby": [{"room": "backyard", "present": [{"id": "npc:3", "name": "Cleo Park"}, {"id": "npc:4", "name": "Dara Voss"}]}],
    },
    "house": [{"name": "Alice Hart", "status": "active"}, {"name": "Cleo Park", "status": "active"}, {"name": "Dara Voss", "status": "active"}],
}


def _wall_text(monkeypatch, user, text, state=STATE2):
    async def fake_state(user=None, **k):
        return state
    monkeypatch.setattr(orwell_engine, "get_game_state", fake_state)
    return _run(ch.screen_presence_wall(user, text))


def test_a_leaver_shown_sitting_at_the_table_is_still_caught(monkeypatch):
    _serve("u1160f", {"left": ["Cleo Park"], "arrived": []})
    out = _wall_text(monkeypatch, "u1160f", "Cleo sits at the table sipping tea. Alice shrugs.")
    assert "Cleo" not in out and "Alice shrugs" in out


def test_a_leaver_shown_leaving_passes(monkeypatch):
    _serve("u1160g", {"left": ["Cleo Park"], "arrived": []})
    t = "Cleo stands, says goodbye, and heads out. Alice shrugs."
    assert _wall_text(monkeypatch, "u1160g", t) == t


def test_one_handed_over_as_arriving_may_be_shown_present(monkeypatch):
    _serve("u1160h", {"left": [], "arrived": ["Dara Voss"]})
    t = "Dara sits at the table sipping tea. Alice shrugs."
    assert _wall_text(monkeypatch, "u1160h", t) == t


def test_a_turn_with_no_brief_has_an_empty_list():
    _serve("u1160i", {"left": ["Cleo Park"], "arrived": ["Dara Voss"]})
    assert sb.handed_over("u1160i") == {"left": ["Cleo Park"], "arrived": ["Dara Voss"]}
    assert sb.pop("s-u1160i", user="u1160i") is None  # next turn: nothing stashed
    assert sb.handed_over("u1160i") == {"left": [], "arrived": []}

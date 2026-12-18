"""ORW-1300 criterion 3 and ORW-1248/1672: the season read needs (a) which kind the reading committed on which turn, and (b) the temperature each deciding call went out with. Names, ids and numbers only."""
import asyncio
import importlib
import json

importlib.import_module("src.agent_tools")
rd = importlib.import_module("src.reading_dispose")
af = importlib.import_module("src.act_first")
pm = importlib.import_module("src.orwell_player_move")
ti = importlib.import_module("src.tool_implementations")
led = importlib.import_module("src.orwell_sync_ledger")
llm_core = importlib.import_module("src.llm_core")
llm_trace = importlib.import_module("src.llm_trace")
tl = importlib.import_module("src.orwell_token_ledger")

ROSTER = {"hg1": "Alpha Stone"}


class Eng:
    async def game_status(self, user=None):
        return {"pending": {}, "timeOfDay": "afternoon", "started": True}

    async def whereabouts(self, user=None, **k):
        return {"room": "living-room"}

    async def get_game_state(self, user=None, **k):
        return {"started": True, "house": [{"id": "hg1", "name": "Alpha Stone", "status": "active"}]}

    async def resolve_player_move(self, *a, **k):
        return {"playerMove": None, "whereabouts": {}}


def test_a_committed_act_is_counted_by_its_kind_for_the_turn_row(monkeypatch):
    monkeypatch.setenv("ORWELL_WORLD_FIRST", "1")
    monkeypatch.setenv("ORWELL_READING_CALL", "1")
    pm._DECIDED.discard("cu")
    af.take_stash("cu")

    async def fake_move(content, owner=None):
        return {"output": json.dumps({"room": json.loads(content)["room"]}), "exit_code": 0}

    monkeypatch.setattr(ti, "do_move_to", fake_move)
    reading = {"proposals": [{"kind": "move", "targets": {"ids": [], "room": "kitchen"}, "words": "x", "pressed": []}], "outcome": "read", "latencyMs": 1.0}
    led._PENDING_COUNTERS.pop(led._key("cu"), None)
    assert asyncio.run(rd.dispose_before_narrator("take me to the kitchen", "cu", "m1", engine=Eng(), reading=reading)) is True
    c = led.this_turn_counters("cu")
    assert c.get("reading-commit:act-moveTo") == 1 and not any("kitchen" in k for k in c)  # the kind, never the place or the words


def test_the_archive_row_carries_the_temperature_and_the_call_site_of_a_tool_call(monkeypatch):
    rows = []
    monkeypatch.setattr(llm_trace, "record_llm_call", lambda **kw: rows.append(kw))

    class R:
        is_success = True

        def json(self):
            return {"choices": [{"finish_reason": "tool_calls", "message": {"tool_calls": [{"function": {"name": "t", "arguments": "{}"}}]}}], "usage": {}}

    class C:
        async def post(self, *a, **k):
            return R()

    monkeypatch.setattr(llm_core, "_get_http_client", lambda: C())
    out = asyncio.run(llm_core.llm_tool_call_async("https://api.example.test/v1", "some-model", [{"role": "user", "content": "hi"}], [{"type": "function", "function": {"name": "t"}}], temperature=0.0))
    assert out[0]["name"] == "t" and len(rows) == 1
    assert rows[0]["kind"] == "tool-call" and rows[0]["temperature"] == 0.0 and rows[0]["ok"] is True and not rows[0].get("messages")  # no message text in the row


def test_the_deciding_modules_have_call_site_names():
    for mod, site in (("reading_call", "reading-call"), ("reading_turn", "reading-call"), ("plan_commit", "plan-commit"), ("canon_judge", "canon-judge")):
        assert tl._DECIDING_SITE_BY_MODULE[mod] == site
    assert llm_trace._call_site("x-site") == "x-site"


def test_the_token_ledgers_call_site_labels_are_unchanged_by_the_deciding_site_names():
    """ORW-1248: the deciding-call names live in their own map and feed only the archive's `callSite`. The ledger's labels (which the cost readers key on) must not move: none of the deciding modules is in the ledger's map."""
    from src import orwell_token_ledger as tl
    assert not (set(tl._DECIDING_SITE_BY_MODULE) & set(tl._SITE_BY_MODULE))
    assert tl._SITE_BY_MODULE["faithfulness"] == "faithfulness" and tl._SITE_BY_MODULE["orwell_portraits"] == "portrait"

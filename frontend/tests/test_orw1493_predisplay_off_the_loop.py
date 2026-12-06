"""ORW-1493: the pre-display check never holds the event loop past the loop-lag guard during a live turn, and the start-up tool connections
do not hold it either.

Prod 12-04 (Kevin's playthrough), the ORW-1461 guard's first catches: 368 ms held by `setting_room_conflict <- player_room_conflict <-
conflict_details <- split/drop` in a live turn, and 297 ms held by `from mcp import ...` in `_connect_stdio` right after a deploy.
Measured on the season fixture below (15 houseguests, 12 rooms, 7 in the kitchen, two asleep, an alliance, a deal, a whole-house event; a
71-sentence reply of ordinary narration with quoted talk): one `conflict_details` over the whole reply takes about 30 ms, but the running-prefix
passes judge every prefix (quadratic) and ran the quote scan eight times per prefix: about 0.9 s per pass on main. The quote scan is now
memoized (about 0.46 s per pass, same answers) and the passes run in a worker thread; the turn waits for them, the loop does not.
Stubbed model and engine, invented names, no network.
"""
import asyncio
import importlib
import random
import sys

import pytest

from tests.test_orw408_sentence_rewrite import _drive

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off")]

G = importlib.import_module("src.loop_lag_guard")
PD = importlib.import_module("src.predisplay_check")
GUARD_S = 0.25

ROOMS = {"kitchen": "the kitchen", "living-room": "the living room", "backyard": "the backyard", "pool": "the pool deck", "diary-room": "the diary room",
         "hoh-room": "the HOH room", "bedroom-1": "the red bedroom", "bedroom-2": "the blue bedroom", "bedroom-3": "the green bedroom", "storage": "the storage room",
         "gym": "the gym", "lounge": "the lounge"}
NAMES = ["Marla Quinn", "Theo Banks", "Priya Shah", "Dev Okafor", "Lena Voss", "Rafe Ortiz", "June Park", "Cal Hughes", "Nia Brooks", "Owen Reyes",
         "Tess Morrow", "Bo Lind", "Iris Cole", "Gus Wren", "Ada Fenn"]
SEASON = {
    "asleep": [{"name": "Ada Fenn"}, {"name": "Gus Wren"}],
    "daySchedule": {"next": "veto-ceremony", "tomorrow": True},
    "ceremony": {"veto": {"holder": {"name": "Theo Banks"}, "decision": {"made": False}}},
    "eviction": {},
    "whereabouts": {"room": "kitchen", "roomNames": ROOMS, "present": [{"name": n} for n in NAMES[:7]],
                    "houseEvent": {"kind": "meeting", "room": "living-room"}},
    "timeOfDay": "evening", "earlyMorning": False,
    "deals": [{"with": {"name": "Priya Shah"}, "status": "open"}], "houseMeetingHeard": None,
    "alliances": [{"name": "The Quiet Four", "members": [{"name": n} for n in NAMES[:4]]}], "alliancePitches": [],
    "house": [{"name": n, "status": "active"} for n in NAMES],
}
LINES = [
    'Marla leans against the counter and folds her arms. "You really think Theo keeps it on?" she asks, eyes on the hallway.',
    "The kitchen smells of burnt toast and lemon cleaner, and somebody left the radio humming low by the sink.",
    'Priya slides onto the stool beside you. "We need numbers before tomorrow," she says quietly.',
    "Dev wanders past with a mug, pauses, then keeps walking toward the backyard door without a word.",
    'Lena laughs at something on the far side of the room. "Not a chance," she calls back.',
    "Outside, the pool lights flicker on one by one, throwing blue across the glass.",
    'Rafe drums his fingers on the table. "If the veto stays on, I am done," he mutters, half to himself.',
    "June catches your eye and gives the smallest nod, like a promise she has not said yet.",
    'Theo walks in, grabs an apple, and says, "Nobody panic, I have not decided anything."',
    "The fridge door swings shut, and the room goes quiet for a moment longer than it should.",
]


def _reply(n=45, seed=4):
    r = random.Random(seed)
    return " ".join(r.choice(LINES) for _ in range(n)) + " "


@pytest.fixture(autouse=True)
def _rewrite_on(monkeypatch):
    monkeypatch.setenv("ORWELL_PREDISPLAY_REWRITE", "1")  # on in prod: the split and the drop run in the turn


def _guarded_turn(monkeypatch, text, redo=""):
    """One live game turn (the real agent loop, held reply, stubbed model and engine) under the loop-lag guard."""
    from src import agent_loop as al
    real = al.stream_agent_loop
    box = {}

    async def guarded(*a, **k):
        guard = G.LoopLagGuard(threshold_s=GUARD_S)
        guard.start()
        box["guard"] = guard
        try:
            async for c in real(*a, **k):
                yield c
            await asyncio.sleep(0.2)  # let the watcher see the loop answer again
        finally:
            guard.stop()
    monkeypatch.setattr(al, "stream_agent_loop", guarded)
    # the turn's sync-ledger write ends in an fsync on the loop; on this test box's disk that alone took ~440 ms. Prod showed no such catch,
    # and it is not this card's frame, so it is left out here to keep the measure on the pre-display check (reported on ORW-1493).
    monkeypatch.setattr(al, "_record_sync_ledger_turn", lambda *a, **k: None)
    words = text.split(" ")
    deltas = [" ".join(words[i:i + 12]) + " " for i in range(0, len(words), 12)]
    emitted, cont, _stored, _n = _drive(monkeypatch, rounds_scripts=[{"deltas": deltas}], state=SEASON, redo=redo)
    box["cont"] = cont
    return emitted, box["guard"]


def test_the_predisplay_check_of_a_long_reply_never_holds_the_loop(monkeypatch):
    PD._scan_quotes_cached.cache_clear() if hasattr(PD, "_scan_quotes_cached") else None
    text = _reply()
    assert len(PD._parts(text)) >= 70
    calls = []
    real_split = PD.split_at_first_conflict

    def spy(*a, **k):
        calls.append(1)
        return real_split(*a, **k)
    monkeypatch.setattr(PD, "split_at_first_conflict", spy)
    emitted, guard = _guarded_turn(monkeypatch, text)
    assert calls, "the pre-display split never ran in the turn"
    assert emitted.strip() == text.strip()                    # nothing in this reply conflicts: shown whole, as before
    print(f"[orw1493] max loop lag {guard.max_lag_s * 1000:.0f} ms")
    # ORW-1427: a loaded host delays every thread; only what the app itself held counts (loop_lag_guard.held_s / real_stalls)
    assert G.held_s(guard) < GUARD_S, f"the event loop was held {G.held_s(guard) * 1000:.0f} ms (host delay {guard.max_watch_oversleep_s * 1000:.0f} ms): {guard.records}"
    assert G.real_stalls(guard, GUARD_S) == [], guard.records
    assert not any("predisplay_check" in f for r in G.stalls() for f in r.get("frames", []))


def test_a_withheld_sentence_and_a_whole_redo_never_hold_the_loop(monkeypatch):
    """The prod shape (12-04 04:14Z): a sentence contradicts the clock and is withheld, the reply is redone whole, and the redo is checked
    sentence by sentence before it is shown: one running-prefix pass over a full reply."""
    PD._scan_quotes_cached.cache_clear() if hasattr(PD, "_scan_quotes_cached") else None
    bad = "Bright morning light spills across the counter. "
    assert [c.fact for c in PD.conflict_details(bad, SEASON, zero_clocks=False)] == [PD.FACT_TIME_JUMP]
    redo = _reply(45, seed=9)
    passes = []
    real_drop = PD.drop_conflicting_sentences

    def spy(text, *a, **k):
        passes.append(len(PD._parts(text)))
        return real_drop(text, *a, **k)
    monkeypatch.setattr(PD, "drop_conflicting_sentences", spy)
    emitted, guard = _guarded_turn(monkeypatch, _reply(20, seed=5) + bad + _reply(10, seed=6), redo=redo)
    assert passes and max(passes) >= 70, passes                # the drop pass judged the whole redo
    assert "morning light" not in emitted                      # the check decided as before: the conflicting sentence is never shown
    print(f"[orw1493] max loop lag {guard.max_lag_s * 1000:.0f} ms")
    # ORW-1427: a loaded host delays every thread; only what the app itself held counts (loop_lag_guard.held_s / real_stalls)
    assert G.held_s(guard) < GUARD_S, f"the event loop was held {G.held_s(guard) * 1000:.0f} ms (host delay {guard.max_watch_oversleep_s * 1000:.0f} ms): {guard.records}"
    assert not any("predisplay_check" in f for r in guard.records for f in r.get("frames", []))


def test_the_quote_scan_cache_gives_the_same_answers():
    texts = [_reply(30, s) for s in range(3)] + ['He said "hi', 'x "y" z', "5'10\" tall", '“Open” close', '"' + "a" * 700 + ' b']
    for t in texts:
        for q in (False, True):
            assert PD._scan_quotes(t, q) == PD._scan_quotes_cached.__wrapped__(t, q)


def test_the_mcp_client_modules_load_off_the_loop(monkeypatch):
    """The first `from mcp import ...` costs 300-400 ms; the first connection now loads it in a worker thread."""
    import threading
    M = importlib.import_module("src.mcp_manager")
    monkeypatch.setattr(M, "_MCP_LOADED", set())
    seen = []
    real = importlib.import_module

    def spy(name, *a, **k):
        if name.startswith("mcp"):
            seen.append((name, threading.get_ident()))
        return real(name, *a, **k)
    monkeypatch.setattr(importlib, "import_module", spy)

    async def go():
        await M.ensure_mcp_client_imported("stdio")
        await M.ensure_mcp_client_imported("stdio")         # once per transport
        return threading.get_ident()
    loop_thread = asyncio.new_event_loop().run_until_complete(go())
    assert [n for n, _ in seen] == ["mcp", "mcp.client.stdio"]
    assert all(t != loop_thread for _, t in seen)
    assert "mcp.client.stdio" in sys.modules


def test_a_connection_preloads_its_transport_first(monkeypatch):
    M = importlib.import_module("src.mcp_manager")
    order = []

    async def pre(transport):
        order.append(("preload", transport))

    async def conn(self, server_id, name, command, args, env):
        order.append(("connect", server_id))
        return True
    monkeypatch.setattr(M, "ensure_mcp_client_imported", pre)
    monkeypatch.setattr(M.McpManager, "_connect_stdio", conn)
    mgr = M.McpManager()
    assert asyncio.new_event_loop().run_until_complete(mgr.connect_server("s1", "S", "stdio", command="x")) is True
    assert order == [("preload", "stdio"), ("connect", "s1")]

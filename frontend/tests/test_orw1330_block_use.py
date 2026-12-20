"""ORW-1330 (TC-7.6): each kept data block's use, counted per turn and reported per season, so a block is kept only on measured use (and ORW-1328's cuts are
chosen by evidence). Counts only: no reply or block text reaches a counter. Roles only."""
import asyncio
import importlib
import importlib.util
import pathlib
import re

from src import block_use as bu
from src import orwell_sync_ledger as led

chat_helpers = importlib.import_module("routes.chat_helpers")
ROOT = pathlib.Path(__file__).resolve().parents[2]

_acc_spec = importlib.util.spec_from_file_location("orwell_accuracy_report_1330", ROOT / "frontend" / "src" / "orwell_accuracy_report.py")
acc = importlib.util.module_from_spec(_acc_spec)
_acc_spec.loader.exec_module(acc)

PROMPT = "\n".join([
    "You are the narrator.",
    "",
    "WHAT YOU'VE LEARNED (the player's own knowledge, from a real in-game pathway; nothing beyond what each line states):",
    "  - the schemer plans to backdoor the comp beast at the next veto ceremony",
    "  - the ally keeps a lucky coin in the left boot",
    "",
    "THE RULES",
])
BRIEF = "\n".join([
    "4. CANON",
    "Already established about the kitchen (keep it consistent; do not contradict it):",
    "- a chipped blue kettle sits on the back burner",
    "",
    "6. OPEN BETWEEN YOU AND THOSE HERE (things people SAID in earlier scenes ...)",
    "- you said (promise, about the HOH, with the ally): \"I will keep your name out of my mouth all week\"",
    "- you heard the schemer say (claim): \"the floater never votes with the house\"",
    "",
    "7. ALREADY USED (vary it; a repeat reads as a tic)",
    "- Openings used: \"The kitchen hums with quiet\"; begin this turn's sentences another way.",
])
REPLY = ("The chipped blue kettle sits on the back burner, ticking as it cools. The ally leans in. "
         "\"You said you will keep my name out of your mouth all week. I'm holding you to that.\" The schemer says nothing.")


def _counters(user):
    with led._LOCK:
        return dict(led._PENDING_COUNTERS.get(led._key(user), {}))


def _clear(user):
    with led._LOCK:
        led._PENDING_COUNTERS.pop(led._key(user), None)


def test_blocks_are_found_by_header_and_their_items_read_to_the_blank_line():
    got = bu.parse_blocks(PROMPT + "\n\n" + BRIEF)
    assert sorted(got) == ["canon", "learned", "open", "used"]
    assert len(got["learned"]) == 2 and len(got["open"]) == 2 and len(got["canon"]) == 1 and len(got["used"]) == 1
    assert bu.parse_blocks("no blocks here") == {} and bu.parse_blocks(None) == {}


def test_an_item_is_used_when_the_reply_shares_four_words_in_a_row():
    assert bu.items_used(["you said: \"I will keep your name out of my mouth all week\""], REPLY) == 1
    assert bu.items_used(["the schemer plans to backdoor the comp beast"], REPLY) == 0, "a lone name is not a use"
    assert bu.items_used(["a chipped blue kettle sits on the back burner"], "") == 0


def test_a_turn_counts_each_served_block_through_the_post_turn_check(monkeypatch):
    user = "orw1330-a"
    _clear(user)

    async def _no_sig(*a, **k):
        return None
    monkeypatch.setattr(chat_helpers, "_capture_beat_signature", _no_sig)
    bu.note_served(user, PROMPT, reset=True)   # the moment prompt starts the turn
    bu.note_served(user, BRIEF)                # the brief adds to it
    asyncio.get_event_loop().run_until_complete(chat_helpers.record_post_turn_desync_check(user, REPLY))
    c = _counters(user)
    assert c.get("block-sent:learned") == 2 and "block-used:learned" not in c
    assert c.get("block-sent:open") == 2 and c.get("block-used:open") == 1
    assert c.get("block-sent:canon") == 1 and c.get("block-used:canon") == 1
    assert c.get("block-sent:used") == 1 and "block-used:used" not in c
    assert "threads" not in "".join(c), "a block not served is not counted"
    assert all(isinstance(v, int) for v in c.values()), "counts only"
    _clear(user)
    asyncio.get_event_loop().run_until_complete(chat_helpers.record_post_turn_desync_check(user, REPLY))
    assert not [k for k in _counters(user) if k.startswith("block-")], "the turn is forgotten once counted"


def test_a_new_turn_resets_what_was_served_and_a_failed_prompt_serves_nothing():
    user = "orw1330-b"
    bu.note_served(user, BRIEF, reset=True)
    bu.note_served(user, None, reset=True)
    seen = []
    assert bu.count_turn(user, REPLY, lambda u, n, k: seen.append(n)) == {} and seen == []


def test_the_season_report_rolls_up_turns_and_items_per_block():
    rows = [{"counters": {"block-sent:open": 2, "block-used:open": 1, "block-sent:used": 3}},
            {"counters": {"block-sent:open": 1, "block-sent:used": 2, "block-used:used": 1}},
            {"counters": {"block-sent:open": True}}, {"counters": "bad"}, {}]
    r = acc.season_block_use(rows)
    assert r["open"] == {"turns": 2, "turnsUsed": 1, "items": 3, "itemsUsed": 1, "turnRate": 0.5, "itemRate": 0.333, "reads": "use"}
    assert r["used"]["turnsUsed"] == 1 and r["used"]["reads"] == "repeat (lower is better)"
    full = acc.report_from_rows([dict(r, ts=1_000 + i, turnId=f"t{i}") for i, r in enumerate(rows[:2])])
    assert full["blockUse"]["open"]["turns"] == 2 and full["blockUse"]["used"]["itemsUsed"] == 1


def test_the_doctor_line_names_each_counted_block():
    line = acc._block_line({"blockUse": acc.season_block_use([{"counters": {"block-sent:open": 2, "block-used:open": 1, "block-sent:used": 1, "block-used:used": 1}}])})
    assert line == ", block use (turns used/served): open 1/1, used 1/1 repeats"
    assert acc._block_line({}) == ""


def test_the_block_ids_and_headers_match_the_engine_and_the_report():
    assert tuple(b for b, _ in bu.BLOCKS) == acc.BLOCK_USE_IDS
    src = "".join((ROOT / "src" / "engine" / f).read_text(encoding="utf-8") for f in ("roomCanon.ts", "showBrief.ts", "openLedger.ts", "narrationUsage.ts", "momentPrompts.ts"))
    for _, prefix in bu.BLOCKS:
        assert prefix in src, f"the engine no longer writes the {prefix!r} header"


def test_framing_and_context_feed_the_counter():
    s = (ROOT / "frontend" / "routes" / "chat_helpers.py").read_text(encoding="utf-8")
    # keyed by the chat session too (review 12-20: two windows on one game must not score each other's served blocks)
    assert "_block_use.note_served(user, gm_prompt, reset=True, session_id=session_id)" in s
    assert "_block_use.note_served(user, _brief_text, session_id=session_id)" in s
    assert "_block_use.count_turn(user, narration, _note_counter, session_id=session_id)" in s
    loop = (ROOT / "frontend" / "src" / "agent_loop.py").read_text(encoding="utf-8")
    assert re.search(r"record_post_turn_desync_check\(owner,[^\n]*session_id=session_id", loop)


# ── after-merge review 12-20 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_curly_apostrophe_in_the_reply_matches_the_item_straight_one():
    from src import block_use as bu
    assert bu.items_used(['you said (promise): "I\'ll keep your name out of it"'], "You’ll keep my name out of it, the houseguest says.") == 1


def test_the_engine_frame_of_an_item_is_not_a_use():
    """A reply that only names the speaker ("you heard <Name> ...") shares the frame, not the claim."""
    from src import block_use as bu
    item = 'you heard Role Alpha say (claim): "the floater never votes with the house"'
    assert bu.items_used([item], "You heard Role Alpha laugh from the kitchen.", block="open") == 0
    assert bu.items_used([item], "Everyone knows the floater never votes with the house.", block="open") == 1
    bio = "Role Alpha: grew up over a bakery in the old town"
    assert bu.items_used([bio], "Role Alpha: grew up somewhere else entirely, she says.", block="canon") == 0
    assert bu.items_used([bio], "She grew up over a bakery, and it shows.", block="canon") == 1


def test_each_quote_is_matched_on_its_own_and_a_short_one_whole():
    """Self-review 12-20: runs never span two quotes; a quote shorter than the run counts when all of it is said; quote-only matching is for
    OPEN BETWEEN (its first quote) and ALREADY USED, never a CANON detail that only contains a quote."""
    from src import block_use as bu
    used = 'Openings used: "she lifts her chin", "the room goes"'
    assert bu.items_used([used], "The room goes quiet.", block="used") == 1
    assert bu.items_used([used], "And then the room goes quiet.", block="used") == 0
    assert bu.items_used([used], "She lifts the room with one look.", block="used") == 0
    promise = 'you said (promise): "count me in" [broken: "changed my mind about the whole thing"]'
    assert bu.items_used([promise], "You said count me in, and she remembers.", block="open") == 1
    assert bu.items_used([promise], "You changed your mind about the whole thing.", block="open") == 0
    sign = 'the sign over the door reads "No Pets"'
    assert bu.items_used([sign], "The sign over the door still hangs crooked.", block="canon") == 1


def test_a_two_letter_first_name_counts_for_a_thread():
    from src import block_use as bu
    assert bu.items_used(["a deal with Jo Role: still standing"], "Jo reminds you the deal still stands.", block="threads") == 1


def test_the_served_store_is_bounded():
    from src import block_use as bu
    for i in range(bu._MAX_SERVED + 50):
        bu.note_served("role-user", "4. CANON\n- a detail of the room that is long enough\n", reset=True, session_id="s%d" % i)
    assert len(bu._SERVED) <= bu._MAX_SERVED
    assert bu._key("role-user", "s%d" % (bu._MAX_SERVED + 49)) in bu._SERVED and bu._key("role-user", "s0") not in bu._SERVED
    bu._SERVED.clear()


def test_an_open_thread_is_used_when_the_reply_names_the_counterpart_and_the_tie():
    from src import block_use as bu
    deal = "a deal with Role Alpha: running out"
    owed = "a promise you owe Role Beta: still open"
    assert bu.items_used([deal], "Alpha reminds you the arrangement ends this week.", block="threads") == 1
    assert bu.items_used([deal], "Alpha laughs in the kitchen.", block="threads") == 0
    assert bu.items_used([owed], "Beta asks whether you meant what you promised.", block="threads") == 1
    assert bu.items_used([deal, owed], "Nobody talks about anything.", block="threads") == 0


def test_two_windows_on_one_game_keep_their_own_served_blocks():
    from src import block_use as bu
    brief_a = "4. CANON\n- the red mug on the counter is chipped at the rim\n"
    brief_b = "4. CANON\n- the hallway mirror has a crack along one edge\n"
    bu.note_served("role-user", brief_a, reset=True, session_id="window-a")
    bu.note_served("role-user", brief_b, reset=True, session_id="window-b")
    seen = []
    got_a = bu.count_turn("role-user", "The red mug on the counter is chipped at the rim again.", lambda *a: seen.append(a), session_id="window-a")
    got_b = bu.count_turn("role-user", "Nothing about the mirror.", lambda *a: seen.append(a), session_id="window-b")
    assert got_a == {"canon": {"sent": 1, "used": 1}} and got_b == {"canon": {"sent": 1, "used": 0}}



def test_short_shapes_slots_possessives_and_learned_frames():
    """Self-review of #4765: a one-word quote never counts; a short opener counts only at a sentence edge; a name slot stands for any name; her/his are
    "their"; a learned item's provenance frame is not a use."""
    from src import block_use as bu
    assert bu.items_used(['you said: "yes"'], "Yes, she says, and walks off.", block="open") == 0
    assert bu.items_used(['Openings used: "it is"'], "Somehow it is late already.", block="used") == 0
    assert bu.items_used(['Openings used: "it is"'], "It is late already.", block="used") == 1
    assert bu.items_used(['Openings used: "<name> lifts their"'], "Role Alpha lifts her glass.", block="used") == 1
    assert bu.items_used(['Worn gestures: "lifts their glass"'], "She lifts her glass again.", block="used") == 1
    learned = 'Role Alpha: "the floater never votes with the house" (how it sounded: like a warning)'
    assert bu.items_used([learned], "It sounded like a warning to you.", block="learned") == 0
    assert bu.items_used([learned], "The floater never votes with the house, you remember.", block="learned") == 1

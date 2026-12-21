"""ORW-271 slice 2 - the day-ledger prompt view + the author task. Roles only."""
import asyncio
import copy
import json

from src import orwell_day_condense as dc


def _row(role, text, day=None):
    m = {"role": role, "content": text}
    if day is not None:
        m["metadata"] = {"game_day": day}
    return m


def _day_entry(d, text=None, merged=False):
    e = {"day": d, "tier": "day", "events": [f"event {d}a", f"event {d}b"], "themes": ["deal"]}
    if text:
        e["text"] = text
    if merged:
        e["merged"] = True
    return e


def _history():
    rows = [_row("system", "base prompt")]
    for d in (1, 2, 3):
        for i in range(10):
            rows.append(_row("user", f"u{d}.{i}"))          # unstamped user row takes the next assistant day
            rows.append(_row("assistant", f"a{d}.{i}", d))
    return rows


def test_replaces_only_closed_day_rows_and_keeps_today_and_tail():
    rows = _history()
    ledger = [_day_entry(1, "day one text"), _day_entry(2, "day two text")]   # day 3 is today
    before = copy.deepcopy(rows)
    out = dc.apply_prompt_view(rows, ledger)
    assert rows == before                                   # stored history untouched
    texts = [m["content"] for m in out]
    assert any(t.startswith("[Story so far]") for t in texts)
    assert not any(t.startswith(("u1.", "a1.")) for t in texts)   # closed day gone
    assert all(f"a3.{i}" in texts for i in range(10))       # today raw
    assert "a2.9" in texts and "u2.9" in texts              # previous day's tail kept
    assert "a2.3" not in texts                              # previous day's early rows condensed
    assert texts[0] == "base prompt"
    story = next(t for t in texts if t.startswith("[Story so far]"))
    assert "day one text" in story and "day two text" in story


def test_falls_back_to_floor_when_text_absent():
    out = dc.apply_prompt_view(_history(), [_day_entry(1), _day_entry(2)])
    story = next(m["content"] for m in out if m["content"].startswith("[Story so far]"))
    assert "event 1a" in story and "deal" in story


def test_week_entries_first_and_merged_days_skipped():
    ledger = [_day_entry(1, "x", merged=True), _day_entry(2, "two"),
              {"day": 2, "tier": "week", "coversDays": [1, 1], "text": "week one", "events": [], "themes": []}]
    out = dc.apply_prompt_view(_history(), ledger)
    story = next(m["content"] for m in out if m["content"].startswith("[Story so far]"))
    assert story.index("week one") < story.index("two")
    assert "Day 1:" not in story


def test_unstamped_rows_left_alone_and_failsoft():
    rows = [_row("user", "casting chat"), _row("assistant", "casting reply")] + _history()
    out = dc.apply_prompt_view(rows, [_day_entry(1, "t"), _day_entry(2, "t")])
    assert out[0]["content"] == "casting chat"
    assert dc.apply_prompt_view(rows, []) is rows
    assert dc.apply_prompt_view("not a list", [_day_entry(1)]) == "not a list"


def test_flag_off_sends_as_today(monkeypatch):
    monkeypatch.setenv("ORWELL_DAY_CONDENSE", "0")
    rows = _history()
    assert dc.apply_prompt_view(rows, [_day_entry(1, "t"), _day_entry(2, "t")]) is rows


def test_prefix_is_append_only_as_days_close():
    l1 = [_day_entry(1, "one"), _day_entry(2, "two")]
    s1 = dc.build_story_so_far(l1, 2)
    s2 = dc.build_story_so_far(l1 + [_day_entry(3, "three")], 3)
    assert s2.startswith(s1.split(dc.YESTERDAY_HEADER)[0])   # day lines are the append-only prefix; the yesterday record trails


def test_author_input_excludes_tool_rows_and_reasoning():
    SENTINEL = "SEALED-SENTINEL-XYZ"
    hist = [_row("user", "hello", 1),
            _row("assistant", "visible narration", 1),
            {"role": "tool", "content": f"engine result {SENTINEL}", "metadata": {"game_day": 1}},
            {"role": "assistant", "content": "second", "metadata": {"game_day": 1, "thinking": f"reasoning {SENTINEL}"}}]
    text = dc.visible_day_text(hist, 1)
    assert "visible narration" in text and SENTINEL not in text


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_author_task_idempotent_and_failsoft():
    ledger = [_day_entry(1)]
    writes = []

    async def ledger_fn():
        return copy.deepcopy(ledger)

    async def write_fn(day, text, tier="day", covers_days=None):
        writes.append((day, text, tier))
        for e in ledger:
            if e["day"] == day and tier == "day" and "text" not in e:
                e["text"] = text
        return {"accepted": True}

    async def llm(messages):
        return "word " * 300

    hist = [_row("user", "hi", 1), _row("assistant", "there", 1)]
    r = _run(dc.condense_day("u", 1, llm_fn=llm, history=hist, ledger_fn=ledger_fn, write_fn=write_fn))
    assert r["accepted"] and len(writes) == 1 and len(writes[0][1].split()) <= dc.DAY_WORDS
    _run(dc.condense_day("u", 1, llm_fn=llm, history=hist, ledger_fn=ledger_fn, write_fn=write_fn))
    assert len(writes) == 1                                   # idempotent: day already has text

    async def boom(messages):
        raise RuntimeError("provider down")
    ledger.append(_day_entry(2))
    hist2 = [_row("user", "hi", 2), _row("assistant", "there", 2)]
    assert _run(dc.condense_day("u", 2, llm_fn=boom, history=hist2, ledger_fn=ledger_fn, write_fn=write_fn))["reason"] == "error"
    assert _run(dc.condense_day("u", 2, llm_fn=None, history=hist2, ledger_fn=ledger_fn, write_fn=write_fn))["reason"] == "no-model"


def test_week_tier_when_due():
    ledger = [_day_entry(d, f"t{d}") for d in range(1, 16)]
    writes = []

    async def ledger_fn():
        return copy.deepcopy(ledger)

    async def write_fn(day, text, tier="day", covers_days=None):
        writes.append((day, tier, covers_days))
        return {"accepted": True}

    async def llm(messages):
        return "a week"

    _run(dc.condense_day("u", 15, llm_fn=llm, history=[], ledger_fn=ledger_fn, write_fn=write_fn))
    assert (7, "week", [1, 7]) in writes


def test_closed_day_from_turn_in_and_kickoff_noop_without_recap():
    assert dc.closed_day_from_turn_in({"output": json.dumps({"dailyRecap": {"day": 3}})}) == 3
    assert dc.closed_day_from_turn_in({"output": json.dumps({})}) is None
    dc.kickoff_after_turn_in("u", {"output": "{}"})           # no raise, no task


def test_save_stamps_game_day_only_when_given():
    from routes import chat_helpers as ch

    class S:
        model = "m"

        def __init__(self):
            self.history = []

        def add_message(self, m):
            self.history.append(m)

    s = S()
    ch.save_assistant_response(s, None, "sid", "reply", None, incognito=True, game_day=4)
    ch.save_assistant_response(s, None, "sid", "reply2", None, incognito=True)
    assert s.history[0].metadata["game_day"] == 4
    assert "game_day" not in s.history[1].metadata


# ── ORW-387: a provider error must never become the narrator's memory of a day ──────────────────────────

_ERR = ('event: error data: {"status": 400, "text": "DeepSeek returned HTTP 400: Prompt must contain the word '
        "'json' in some form to use 'response_format' of type 'json_object'.\"}")


def test_orw387_error_frame_is_never_visible_text():
    from src import orwell_cast_authoring as ca
    frame = 'event: error\ndata: {"status": 400, "text": "provider said no"}\n\n'
    assert ca._delta_text(frame) == ""
    assert ca._delta_text('data: {"delta": "hello"}') == "hello"      # the control: content still reads


def test_orw387_prose_callers_send_no_response_format(monkeypatch):
    """The day summary is plain prose: forcing json_object makes a strict provider answer 400."""
    from src import orwell_cast_authoring as ca, endpoint_resolver, llm_core
    seen = []

    async def fake_stream(candidates, messages, **kw):
        seen.append(kw.get("response_format"))
        yield 'data: {"delta": "a quiet day"}'

    monkeypatch.setattr(endpoint_resolver, "resolve_endpoint", lambda *a, **k: ("http://x/v1", "m", {}))
    monkeypatch.setattr(endpoint_resolver, "resolve_utility_fallback_candidates", lambda **k: [])
    monkeypatch.setattr(llm_core, "stream_llm_with_fallback", fake_stream)
    msgs = [{"role": "user", "content": "x"}]
    prose = _run(ca._resolve_llm_fn("u", json_mode=False))
    assert _run(prose(msgs)) == "a quiet day"
    structured = _run(ca._resolve_llm_fn("u"))
    _run(structured([{"role": "user", "content": "Reply with one JSON object."}]))
    assert seen == [None, {"type": "json_object"}]                    # a JSON prompt stays structured


def test_orw387_condense_resolves_a_prose_fn(monkeypatch):
    from src import orwell_cast_authoring as ca
    asked = {}

    async def fake_resolve(owner, **kw):
        asked.update(kw)
        return None

    monkeypatch.setattr(ca, "_resolve_llm_fn", fake_resolve)
    _run(dc.run_condense("u", 1))
    assert asked.get("json_mode") is False


def test_orw387_error_text_is_not_written_and_not_shown():
    ledger = [_day_entry(1)]
    writes = []

    async def ledger_fn():
        return ledger

    async def write_fn(day, text, tier="day", covers_days=None):
        writes.append((day, text))
        return {"accepted": True}

    async def bad(messages):
        return _ERR

    hist = [_row("user", "hi", 1), _row("assistant", "there", 1)]
    r = _run(dc.condense_day("u", 1, llm_fn=bad, history=hist, ledger_fn=ledger_fn, write_fn=write_fn))
    assert not r["accepted"] and writes == []
    poisoned = [_day_entry(1, _ERR)]
    story = dc.build_story_so_far(poisoned, 1)
    assert "HTTP 400" not in story and "event 1a" in story            # falls back to the engine's own lines


def test_orw387_poisoned_and_missing_days_are_reauthored():
    ledger = [_day_entry(1, _ERR), _day_entry(2), _day_entry(3)]
    writes = []

    async def ledger_fn():
        return ledger

    async def write_fn(day, text, tier="day", covers_days=None):
        writes.append((day, text))
        for e in ledger:
            if e["day"] == day:
                e["text"] = text
        return {"accepted": True}

    async def llm(messages):
        return "a real summary"

    hist = [_row("user", "hi", d) for d in (1, 2, 3)] + [_row("assistant", "there", d) for d in (1, 2, 3)]
    _run(dc.condense_day("u", 3, llm_fn=llm, history=hist, ledger_fn=ledger_fn, write_fn=write_fn))
    assert sorted(d for d, _ in writes) == [1, 2, 3]
    assert dc.days_needing_summary(ledger) == []
    assert dc.days_needing_summary([_day_entry(1, _ERR), _day_entry(2, "fine")]) == [1]


# ── ORW-402: three-layer day memory (layers 1 and 2) ──────────────────────────────

def _long_day(day=1, rows=60, fact_row=2):
    out = []
    for i in range(rows):
        body = ("filler talk about the house and chores " * 12).strip()
        if i == fact_row:
            body = "FACT-EARLY the roleA promised roleB a private alliance. " + body
        out.append(_row("user", f"p{i}", day))
        out.append(_row("assistant", f"n{i} {body}", day))
    return out


def test_orw402_visible_day_text_keeps_the_whole_day():
    text = dc.visible_day_text(_long_day(), 1)
    assert len(text) > dc._MAX_INPUT_CHARS               # the old tail clip would have cut the start
    assert "FACT-EARLY" in text


def test_orw402_word_budget_scales_with_day_length():
    assert dc.day_word_budget(500) == dc.DAY_WORDS
    assert dc.day_word_budget(8000) > dc.DAY_WORDS
    assert dc.day_word_budget(10 ** 7) == dc.DAY_WORDS_MAX
    assert dc.day_word_budget(8000) <= dc.day_word_budget(16000)


def test_orw402_early_fact_reaches_summary_input_and_stored_path():
    ledger = [_day_entry(1)]
    writes, calls = [], []

    async def ledger_fn():
        return copy.deepcopy(ledger)

    async def write_fn(day, text, tier="day", covers_days=None):
        writes.append(text)
        return {"accepted": True}

    async def llm(messages):  # echoes the key lines it was shown
        calls.append(messages)
        body = messages[-1]["content"]
        return " ".join(ln.split("FACT-EARLY", 1)[1][:40] and "FACT-EARLY" + ln.split("FACT-EARLY", 1)[1][:40]
                        for ln in body.splitlines() if "FACT-EARLY" in ln) or "nothing"

    r = _run(dc.condense_day("u", 1, llm_fn=llm, history=_long_day(), ledger_fn=ledger_fn, write_fn=write_fn))
    assert r["accepted"]
    assert len(calls) > 2                                  # chunked: several chunk calls plus a merge call
    assert any("FACT-EARLY" in c[-1]["content"] for c in calls[:-1])
    assert "FACT-EARLY" in writes[0]


def test_orw402_key_list_survives_the_word_clip():
    ledger = [_day_entry(1)]
    writes = []

    async def ledger_fn():
        return copy.deepcopy(ledger)

    async def write_fn(day, text, tier="day", covers_days=None):
        writes.append(text)
        return {"accepted": True}

    async def llm(messages):
        return "word " * 900 + "\nKey list: promise to roleB; nickname Sunshine"

    _run(dc.condense_day("u", 1, llm_fn=llm, history=_long_day(), ledger_fn=ledger_fn, write_fn=write_fn))
    assert "nickname Sunshine" in writes[0]
    assert len(writes[0].split("Key list:")[0].split()) <= dc.DAY_WORDS_MAX


def test_orw402_prompt_view_shows_full_engine_record_for_yesterday():
    events = [f"event number {i}" for i in range(12)]
    e1 = {"day": 1, "tier": "day", "events": ["old1"], "themes": ["deal"], "text": "day one summary"}
    e2 = {"day": 2, "tier": "day", "events": events, "themes": ["rift"], "text": "day two summary"}
    out = dc.apply_prompt_view(_history(), [e1, e2])
    story = next(m["content"] for m in out if m["content"].startswith(dc.STORY_HEADER))
    assert "day two summary" in story
    assert all(ev in story for ev in events)             # the whole record, not the first 6
    assert "old1" not in story                           # older days stay compact (summary only)
    assert story.rstrip().endswith("; ".join(events))    # the record trails the day lines


def test_orw402_a_failed_chunk_writes_nothing_so_the_day_is_retried():
    """A long day is summarised chunk by chunk. If ONE chunk call comes back empty (a provider error mid-run), the day
    must not be stored with a hole in it: the engine keeps the first authored text for good."""
    ledger = [_day_entry(1)]
    writes = []
    calls = {"n": 0}

    async def ledger_fn():
        return ledger

    async def write_fn(day, text, tier="day", covers_days=None):
        writes.append((day, text))
        return {"accepted": True}

    async def flaky(messages):
        calls["n"] += 1
        return "" if calls["n"] == 2 else "a note about this part of the day"

    hist = []
    for i in range(40):
        hist.append(_row("user", f"player line {i} " + "x" * 400, 1))
        hist.append(_row("assistant", f"narration {i} " + "y" * 400, 1))
    assert len(dc._chunks(dc.visible_day_text(hist, 1))) >= 3          # the control: this day really is chunked
    r = _run(dc.condense_day("u", 1, llm_fn=flaky, history=hist, ledger_fn=ledger_fn, write_fn=write_fn))
    assert calls["n"] >= 2, "review of #2725: the injected failure (the second chunk call) was really reached"
    assert not r["accepted"] and writes == []


def test_orw437_a_heal_task_started_for_one_game_writes_nothing_into_the_next(monkeypatch):
    """review of #2685: the background author task is tied to the game that started it; once the game session changes
    (a reset / new season) it is a no-op and its write is refused, even though it reuses the same day number."""
    from src import orwell_cast_authoring as ca
    from src import orwell_game_session as gs
    from src import orwell_engine as oe
    sids = {"now": "game-A"}
    monkeypatch.setattr(gs, "get_game_session", lambda user: sids["now"])
    written = []

    async def fake_resolve(fn, owner, **kw):
        async def llm(messages, **k):
            sids["now"] = "game-B"          # the reset lands while the model call is in flight
            return "a fresh summary of the old game"
        return llm

    async def fake_ledger(user=None):
        return [_day_entry(1)]

    async def fake_write(day, text, **kw):
        written.append(day)
        return {"accepted": True}

    import types
    from src import ai_interaction as ai
    hist = [_row("user", "hi", 1), _row("assistant", "there", 1)]
    mgr = types.SimpleNamespace(get_session=lambda sid: types.SimpleNamespace(history=hist))
    monkeypatch.setattr(ai, "get_session_manager", lambda: mgr)
    monkeypatch.setattr(ca, "_resolve_llm_fn", lambda *a, **k: None)
    monkeypatch.setattr(ca, "resolve_prose_llm_fn", fake_resolve)
    monkeypatch.setattr(oe, "day_ledger", fake_ledger)
    monkeypatch.setattr(oe, "record_day_summary", fake_write)
    r = _run(dc.run_condense("u", 1, "game-A"))
    assert sids["now"] == "game-B", "the model call must really have run (the reset lands during it)"
    assert written == [], "the old game's summary must never be written into the new game"
    # a task started for a game that is already gone does nothing at all
    assert _run(dc.run_condense("u", 1, "game-A"))["reason"] == "game-changed"
    sids["now"] = "game-A"
    _run(dc.run_condense("u", 1))  # no sid given (legacy callers): unchanged behaviour, writes
    # the heal bookkeeping is per game: the retry counter of game A does not mute game B
    assert written == [1]
    sids["now"] = "game-A"
    k_a = f"u:{dc._game_sid('u')}:1"
    sids["now"] = "game-B"
    assert f"u:{dc._game_sid('u')}:1" != k_a


def test_orw437_heal_picks_the_oldest_day_with_tries_left_and_charges_every_day_it_attempts(monkeypatch):
    """review of #2668: an exhausted newest day must not starve older missing days; tries are charged per attempted day."""
    from src import orwell_game_session as gs
    monkeypatch.setattr(gs, "get_game_session", lambda user: "g1")
    monkeypatch.setattr(dc, "enabled", lambda: True)
    monkeypatch.setattr(dc, "_HEAL_TRIES", {})
    monkeypatch.setattr(dc, "_IN_FLIGHT", set())
    ran = []

    async def fake_run(owner, day, sid=None, heal_days=None):
        ran.append(day)
        return {}

    monkeypatch.setattr(dc, "run_condense", fake_run)
    ledger = [_day_entry(1), _day_entry(2), _day_entry(3)]
    dc._HEAL_TRIES["u:g1:1"] = dc._HEAL_TRIES_MAX  # the oldest day is already exhausted
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    async def go():
        dc.kickoff_heal("u", ledger)
        await asyncio.sleep(0)
        await asyncio.sleep(0)
    loop.run_until_complete(go())
    assert ran == [2], "the oldest day that still has tries left is healed, not only the newest"
    assert dc._HEAL_TRIES["u:g1:2"] == 1 and dc._HEAL_TRIES["u:g1:3"] == 1


def test_orw437_heal_charges_and_attempts_one_shared_batch_when_more_days_are_missing_than_the_cap(monkeypatch):
    """review of #2751: the newest day (5) has used its tries and FIVE days are missing (more than HEAL_DAYS_PER_RUN = 3). Day 1 is selected; exactly days 1-3 are charged AND handed to the worker; day 4 is neither."""
    from src import orwell_game_session as gs
    monkeypatch.setattr(gs, "get_game_session", lambda user: "g1")
    monkeypatch.setattr(dc, "enabled", lambda: True)
    monkeypatch.setattr(dc, "_HEAL_TRIES", {"u:g1:5": dc._HEAL_TRIES_MAX})
    monkeypatch.setattr(dc, "_IN_FLIGHT", set())
    ran = []

    async def fake_run(owner, day, sid=None, heal_days=None):
        ran.append((day, list(heal_days or [])))
        return {}

    monkeypatch.setattr(dc, "run_condense", fake_run)
    ledger = [_day_entry(d) for d in (1, 2, 3, 4, 5)]
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    async def go():
        dc.kickoff_heal("u", ledger)
        await asyncio.sleep(0)
        await asyncio.sleep(0)
    loop.run_until_complete(go())
    assert ran == [(1, [2, 3])]
    assert {k: v for k, v in dc._HEAL_TRIES.items() if k != "u:g1:5"} == {"u:g1:1": 1, "u:g1:2": 1, "u:g1:3": 1}


def test_orw437_condense_day_heals_only_the_days_it_was_handed():
    attempted = []

    async def llm(msgs):
        return "A real summary of the day."

    ledger = [_day_entry(d) for d in (1, 2, 3, 4, 5)]

    async def ledger_fn():
        return ledger

    async def write_fn(day, text, tier="day", covers_days=None):
        attempted.append(day)
        return {"accepted": True}

    hist = [_row("user", "hi", d) for d in (1, 2, 3, 4, 5)] + [_row("assistant", "there", d) for d in (1, 2, 3, 4, 5)]
    _run(dc.condense_day("u", 1, llm_fn=llm, history=hist, ledger_fn=ledger_fn, write_fn=write_fn, heal_days=[2, 3]))
    assert attempted == [1, 2, 3]
    attempted.clear()
    _run(dc.condense_day("u", 1, llm_fn=llm, history=hist, ledger_fn=ledger_fn, write_fn=write_fn))
    assert attempted == [1, 2, 3, 4], "no batch given: the old rule (the selected day plus up to HEAL_DAYS_PER_RUN earlier ones)"


# ── ORW-1778: the floor-only fallback is bounded past 14 days ──────────────────────────────────
def _floor_entry(d, n_events=5, n_themes=4):
    return {"tier": "day", "day": d, "events": [f"ev{d}.{i}" for i in range(n_events)],
            "themes": [f"th{d}.{i}" for i in range(n_themes)]}


def test_recent_floor_days_keep_the_full_floor_and_old_ones_are_bounded():
    ledger = [_floor_entry(d) for d in range(1, 31)]
    story = dc.build_story_so_far(ledger, 30)
    for d in range(17, 31):                                   # the newest 14 days: byte-identical to the old floor text
        assert f"- Day {d}: {dc._entry_text(ledger[d - 1])}" in story
    assert "ev17.4" in story and "th17.3" in story
    old = [x for x in story.splitlines() if x.startswith("- Days ")]
    assert [x.split(" (")[0] for x in old] == ["- Days 1-7", "- Days 8-14", "- Days 15-16"]
    assert all(x.split(" (")[1].split("):")[0].count("th") <= dc.FLOOR_OLD_THEMES for x in old)
    for d in range(1, 17):                                    # every event of every old day is still there
        assert all(f"ev{d}.{i}" in story for i in range(5))
    assert len(story) < len("\n".join(f"- Day {d}: {dc._entry_text(e)}" for d, e in enumerate(ledger, 1)))


def test_authored_old_days_are_never_merged_or_clipped():
    ledger = [_floor_entry(d) for d in range(1, 31)]
    ledger[2] = _day_entry(3, "day three written text")
    story = dc.build_story_so_far(ledger, 30)
    assert "- Day 3: day three written text" in story
    lines = story.splitlines()
    assert [x.split(" (")[0] for x in lines[1:4]] == ["- Days 1-2", "- Day 3: day three written text", "- Days 4-7"]


def test_short_ledgers_are_unchanged():
    ledger = [_floor_entry(d) for d in range(1, 15)]
    story = dc.build_story_so_far(ledger, 14)
    assert story.splitlines()[1:14] == [f"- Day {d}: {dc._entry_text(ledger[d - 1])}" for d in range(1, 14)]


def test_a_day_ageing_out_changes_only_its_own_bucket_line():
    a = dc.build_story_so_far([_floor_entry(d) for d in range(1, 31)], 30).splitlines()
    b = dc.build_story_so_far([_floor_entry(d) for d in range(1, 32)], 31).splitlines()
    assert a[1:3] == b[1:3]                                   # the two full week buckets are byte-stable

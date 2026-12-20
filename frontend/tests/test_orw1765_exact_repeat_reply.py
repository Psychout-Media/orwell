"""ORW-1765: a whole reply that is the same as one of the narrator's last replies in this conversation (after whitespace and markup are normalized) must not reach the player. Real reply
path (the held reply, the one check, its rewrite), stubbed model and engine, roles only."""
import pytest

from test_one_check_wired import BOARD, _on, _rw, _run, _clean, _reading_call_off  # noqa: F401
from test_orw408_sentence_rewrite import _drive, _rewrite_on  # noqa: F401
from test_orw1235_whole_reply import _route_text

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off"), pytest.mark.usefixtures("converted_rules_promoted")]

REPLY = ("The kitchen is quiet. The kettle clicks off and Ana Reed pours two mugs without a word. "
         "Rain taps the glass while the house waits for whatever comes next.")
FRESH = "Ana Reed slides a mug across the counter and nods toward the door. The hallway light flickers once."


def _turn(monkeypatch, deltas, history, owner="o1765", digests=None):
    from src import orwell_engine as oe

    async def board(user=None, timeout=None):
        return dict(BOARD)
    monkeypatch.setattr(oe, "get_game_state", board)
    extra = {}
    _drive(monkeypatch, rounds_scripts=[{"deltas": deltas}], state=BOARD, owner=owner, extra=extra, history=history, digests=digests)
    return _route_text(extra["chunks"])


def _hist(*replies):
    out = []
    for r in replies:
        out += [{"role": "user", "content": "I wait."}, {"role": "assistant", "content": r}]
    return out


def test_a_reply_identical_to_the_last_reply_does_not_reach_the_player(monkeypatch):
    _on(monkeypatch)
    calls = _rw(monkeypatch, FRESH)
    shown = _turn(monkeypatch, [REPLY], _hist(REPLY))
    assert shown.strip() != REPLY.strip()
    assert shown.strip() == FRESH and len(calls) == 1


def test_the_rewrite_note_names_the_repeat_and_the_new_beat(monkeypatch):
    _on(monkeypatch)
    calls = _rw(monkeypatch, FRESH)
    _turn(monkeypatch, [REPLY], _hist(REPLY))
    note = calls[0][-1]["content"]
    assert calls[0][-1]["role"] == "user" and "word for word" in note and "earlier replies" in note and "newest beat" in note
    assert calls[0][-2] == {"role": "assistant", "content": REPLY}


def test_a_rewrite_that_repeats_again_ends_as_the_plain_line_never_the_repeat(monkeypatch):
    _on(monkeypatch)
    calls = _rw(monkeypatch, REPLY)
    shown = _turn(monkeypatch, [REPLY], _hist(REPLY))
    assert REPLY not in shown and "Ana Reed is the only one here with you right now." in shown
    assert len(calls) == 2


def test_any_of_the_last_six_replies_counts_not_only_the_last(monkeypatch):
    _on(monkeypatch)
    _rw(monkeypatch, FRESH)
    others = [f"Rain number {i} runs down the window while the house settles in for the evening." for i in range(4)]
    shown = _turn(monkeypatch, [REPLY], _hist(REPLY, *others))
    assert shown.strip() == FRESH


def test_whitespace_and_markup_do_not_hide_the_repeat(monkeypatch):
    _on(monkeypatch)
    _rw(monkeypatch, FRESH)
    marked = "**" + REPLY.replace(". ", ".\n\n") + "**"
    shown = _turn(monkeypatch, [marked], _hist(REPLY))
    assert shown.strip() == FRESH


def test_the_repeat_is_found_however_the_stream_is_cut(monkeypatch):
    _on(monkeypatch)
    _rw(monkeypatch, FRESH)
    whole = _turn(monkeypatch, [REPLY], _hist(REPLY), owner="o1765-whole")
    cuts = [REPLY[:17], REPLY[17:60], REPLY[60:61], REPLY[61:]]
    split = _turn(monkeypatch, cuts, _hist(REPLY), owner="o1765-split")
    assert whole == split and whole.strip() == FRESH


# ---- negatives ----------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name,history", [
    ("one sentence differs", "different"),
    ("no history", ()),
])
def test_a_reply_that_is_not_an_exact_repeat_of_a_recent_one_is_shown(monkeypatch, name, history):
    _on(monkeypatch)
    calls = _rw(monkeypatch, FRESH)
    if name == "one sentence differs":
        hist = _hist(REPLY.replace("Rain taps the glass", "Wind taps the glass"))
    else:
        hist = []
    shown = _turn(monkeypatch, [REPLY], hist)
    assert shown.strip() == REPLY and calls == []


def test_a_short_reply_is_never_judged(monkeypatch):
    from src.one_check_rules import repeat_reply as rr
    assert rr.repeat_reply_hits("Okay, noted.", {}, type("C", (), {"prior_replies": ("Okay, noted.",)})()) == []
    assert rr.repeat_reply_hits("The HOH looks up.", {}, type("C", (), {"prior_replies": ("The HOH looks up.",)})()) == []


def test_a_repeated_structured_line_inside_a_longer_reply_is_not_a_whole_repeat():
    from src.one_check_rules import repeat_reply as rr
    line = "The nominees stand on the stage while the house watches in silence."
    ctx = type("C", (), {"prior_replies": (line,)})()
    assert rr.repeat_reply_hits(line, {}, ctx), "the whole reply equal to an earlier whole reply is a repeat"
    assert rr.repeat_reply_hits(line + " Ana Reed lowers her eyes.", {}, ctx) == []


def test_the_turns_own_rounds_are_not_history(monkeypatch):
    from src.one_check_turn import prior_replies
    msgs = [{"role": "system", "content": "n"}] + _hist("A" * 50, "B" * 50) + [{"role": "user", "content": "x"}, {"role": "assistant", "content": None, "tool_calls": []}]
    assert prior_replies(msgs) == ("A" * 50, "B" * 50)


# ---- ORW-1765: the whole save, not the prompt's window -------------------------------------------------------------------------------
def _others(n):
    return [f"Rain number {i} runs down the window while the house settles in for the evening." for i in range(n)]


def _save_rows(*replies):
    """The season's saved rows as the chat route reads them (every reply, however far back)."""
    return _hist(*replies)


def test_a_reply_that_came_back_eight_replies_later_is_held(monkeypatch):
    from src.one_check_turn import season_reply_digests
    _on(monkeypatch)
    calls = _rw(monkeypatch, FRESH)
    rows = _save_rows(REPLY, *_others(7))  # the repeat is 8 replies back: past the prompt's last six
    shown = _turn(monkeypatch, [REPLY], _hist(*_others(6)), digests=season_reply_digests(rows))
    assert shown.strip() == FRESH and len(calls) == 1


def test_a_reply_from_far_back_in_a_long_save_is_held_and_a_rewrite_that_repeats_it_ends_as_the_plain_line(monkeypatch):
    from src.one_check_turn import season_reply_digests
    _on(monkeypatch)
    calls = _rw(monkeypatch, REPLY)
    rows = _save_rows(*_others(60), REPLY, *_others(60))
    shown = _turn(monkeypatch, [REPLY], _hist(*_others(6)), digests=season_reply_digests(rows))
    assert REPLY not in shown and "Ana Reed is the only one here with you right now." in shown and len(calls) == 2


def test_a_reply_never_said_in_the_save_is_shown(monkeypatch):
    from src.one_check_turn import season_reply_digests
    _on(monkeypatch)
    calls = _rw(monkeypatch, FRESH)
    shown = _turn(monkeypatch, [REPLY], _hist(*_others(6)), digests=season_reply_digests(_save_rows(*_others(30))))
    assert shown.strip() == REPLY and calls == []


def test_the_digests_keep_the_floor_and_hold_no_text():
    from src.one_check_turn import season_reply_digests
    rows = [{"role": "assistant", "content": "Okay, noted."}, {"role": "user", "content": REPLY}, {"role": "assistant", "content": None}, {"role": "assistant", "content": REPLY}]
    d = season_reply_digests(rows)
    assert len(d) == 1 and all(len(x) == 40 and REPLY not in x for x in d)  # one reply digest: the short, the player's and the empty rows are left out
    assert season_reply_digests(None) == frozenset() and season_reply_digests([object()]) == frozenset()


def test_the_digests_come_from_the_stored_rows_so_a_reload_has_them():
    """No second store: a Session rebuilt from its saved rows (a restart, a reload) yields the same digests, and the chat route's reader hands them to the turn."""
    from core.models import ChatMessage, Session
    from routes.chat_routes import season_reply_digests_of
    rows = [ChatMessage(role=r["role"], content=r["content"]) for r in _save_rows(REPLY, *_others(30))]
    before = season_reply_digests_of(Session(id="s1765", name="n", endpoint_url="http://x", model="m", history=list(rows)), True)
    after = season_reply_digests_of(Session(id="s1765", name="n", endpoint_url="http://x", model="m", history=[ChatMessage(role=m.role, content=m.content) for m in rows]), True)
    from src.one_check_rules.repeat_reply import reply_digest
    assert before == after and reply_digest(REPLY) in before and len(before) == 31
    assert season_reply_digests_of(Session(id="s1765", name="n", endpoint_url="http://x", model="m", history=rows), False) is None


def test_the_route_hands_the_season_digests_to_the_loop_and_reads_the_narrators_scope():
    """The chat route is the only caller that supplies the digests; a dropped kwarg would leave every driver test green. Casting and slash rows are not narrator replies."""
    import inspect
    from core.models import ChatMessage, Session
    from routes import chat_routes
    from routes.chat_routes import season_reply_digests_of
    from src.one_check_rules.repeat_reply import reply_digest
    assert "season_reply_digests=season_reply_digests_of(sess, ctx.game_active)" in inspect.getsource(chat_routes)
    hist = [ChatMessage(role="assistant", content=REPLY, metadata={"phase": "casting"}),
            ChatMessage(role="user", content="go", metadata={"phase": "game"}),
            ChatMessage(role="assistant", content=FRESH, metadata={"phase": "game"}),
            ChatMessage(role="assistant", content=REPLY + " Extra.", metadata={"source": "slash"})]
    d = season_reply_digests_of(Session(id="s1765r", name="n", endpoint_url="http://x", model="m", history=hist), True)
    assert d == frozenset({reply_digest(FRESH)})


# ---- the digest read is cheap on a long save and follows the rows --------------------------------------------------------------------
def _sess(*replies, sid="s1765c"):
    from core.models import ChatMessage, Session
    return Session(id=sid, name="n", endpoint_url="http://x", model="m", history=[ChatMessage(role=r["role"], content=r["content"], metadata={"phase": "game"}) for r in _hist(*replies)])


def test_a_deleted_or_regenerated_reply_leaves_the_set_and_a_new_one_joins_it():
    from core.models import ChatMessage
    from routes.chat_routes import season_reply_digests_of
    from src.one_check_rules.repeat_reply import reply_digest
    sess = _sess(REPLY, FRESH, *_others(5))
    assert {reply_digest(REPLY), reply_digest(FRESH)} <= season_reply_digests_of(sess, True)
    del sess.history[:2]  # the first exchange is deleted (a truncate / regenerate drops the superseded take)
    after = season_reply_digests_of(sess, True)
    assert reply_digest(REPLY) not in after and reply_digest(FRESH) in after
    sess.history.append(ChatMessage(role="assistant", content=REPLY, metadata={"phase": "game"}))
    assert reply_digest(REPLY) in season_reply_digests_of(sess, True)


def test_an_edited_reply_is_digested_from_its_new_content_not_a_remembered_one():
    from routes.chat_routes import season_reply_digests_of
    from src.one_check_rules.repeat_reply import reply_digest
    sess = _sess(REPLY, FRESH)
    season_reply_digests_of(sess, True)
    sess.history[1].content = REPLY + " Another beat lands in the quiet kitchen."
    now = season_reply_digests_of(sess, True)
    assert reply_digest(REPLY) not in now and reply_digest(REPLY + " Another beat lands in the quiet kitchen.") in now


def test_a_late_season_save_digests_each_reply_once_then_reads_the_memo(monkeypatch):
    from routes.chat_routes import season_reply_digests_of
    from src.one_check_rules import repeat_reply as rr
    sess = _sess(*[f"Reply number {i} fills the kitchen with the sound of rain on the glass and the kettle going quiet." * 5 for i in range(300)], sid="s1765big")
    calls = []
    real = rr.reply_digest
    monkeypatch.setattr(rr, "reply_digest", lambda t: calls.append(1) or real(t))
    first = season_reply_digests_of(sess, True)
    n = len(calls)
    again = season_reply_digests_of(sess, True)
    assert again == first and len(first) == 300 and n == 300 and len(calls) == n, "the second read made no digest calls: every row's memo was used"


def test_the_memo_never_leaves_through_a_row_or_a_save():
    from routes.chat_routes import season_reply_digests_of
    sess = _sess(REPLY)
    season_reply_digests_of(sess, True)
    assert hasattr(sess.history[1], "_reply_digest")
    assert "_reply_digest" not in str(sess.history[1].to_dict()) and sess.history[1].to_dict() == {"role": "assistant", "content": REPLY, "metadata": {"phase": "game"}}


@pytest.mark.parametrize("with_game_row", [True, False])
def test_the_digests_cover_exactly_the_rows_the_narrators_prompt_gets(with_game_row):
    """Parity with `get_context_messages` on a mixed history: casting, slash, an unstamped pre-game row, an earlier season, a live season, and a save with no live row at all."""
    from core.models import ChatMessage, Session
    from src.one_check_rules.repeat_reply import reply_digest
    from src.one_check_turn import session_reply_digests

    def row(role, text, **md):
        return ChatMessage(role=role, content=text, metadata=md or None)
    texts = [f"{k} beat, the kitchen goes quiet while the rain keeps tapping the glass over and over." for k in ("old", "cast", "slash", "unstamped", "live", "late", "tool")]
    hist = [row("assistant", texts[0]), row("user", "go", season_start=True), row("assistant", texts[1], phase="casting"), row("assistant", texts[2], source="slash"),
            row("assistant", texts[3])]
    if with_game_row:
        hist += [row("user", "play", phase="game"), row("assistant", texts[4], phase="game")]
    else:
        hist += [row("assistant", texts[4])]
    hist += [row("assistant", None, tool_calls=[]), row("assistant", texts[5], **({"phase": "game"} if with_game_row else {})), row("tool", texts[6])]
    sess = Session(id="s1765p", name="n", endpoint_url="http://x", model="m", history=hist)
    prompt = sess.get_context_messages(exclude_phases={"casting"}, exclude_pre_game=True, current_season_only=True)
    want = {reply_digest(m["content"]) for m in prompt if m["role"] == "assistant"} - {None}
    assert session_reply_digests(sess) == frozenset(want)
    assert reply_digest(texts[0]) not in want and reply_digest(texts[1]) not in want and reply_digest(texts[2]) not in want and reply_digest(texts[6]) not in want
    assert reply_digest(texts[4]) in want and reply_digest(texts[5]) in want and (reply_digest(texts[3]) in want) == (not with_game_row)

"""ORW-1491: an older narrator reply is sent cut to about 1,200 characters; the newest two stay whole; the stored rows are never touched."""
import copy
import inspect

from src import agent_loop
from src import orwell_history_window as hw
from src.settings import DEFAULT_SETTINGS

SENT = "A sentence that says something about the house. "


def _reply(n_chars):
    return (SENT * (n_chars // len(SENT) + 1))[:n_chars]


def _history(lengths):
    msgs = [{"role": "system", "content": "GM prompt"}]
    for i, n in enumerate(lengths):
        msgs.append({"role": "user", "content": f"player line {i}"})
        msgs.append({"role": "assistant", "content": _reply(n)})
    msgs.append({"role": "user", "content": "the current message"})
    return msgs


def test_the_default_is_off_until_a_kit_week_passes():
    assert DEFAULT_SETTINGS["history_row_chars"] == 0
    assert hw.DEFAULT_ROW_CHARS == 0
    assert 'get_setting("history_row_chars", 0)' in inspect.getsource(agent_loop)


def test_older_replies_are_cut_at_a_sentence_and_marked_and_the_newest_two_stay_whole():
    h = _history([2400, 2400, 2400, 2400])
    before = copy.deepcopy(h)
    out = hw.cap_old_reply_chars(h, 1200)
    assert h == before, "the stored rows are never edited"
    replies = [m["content"] for m in out if m["role"] == "assistant"]
    assert len(replies[0]) <= 1200 + len(hw.CUT_MARK) and replies[0].endswith("."+ hw.CUT_MARK)
    assert len(replies[1]) <= 1200 + len(hw.CUT_MARK)
    assert len(replies[2]) == 2400 and len(replies[3]) == 2400


def test_short_replies_protected_rows_tool_calls_and_non_text_rows_are_left_alone():
    h = _history([300, 2400, 2400, 2400, 2400, 2400])
    h[2]["_protected"] = True
    h[2]["content"] = _reply(3000)
    h[4]["content"] = [{"type": "text", "text": "x" * 3000}]
    h[6]["tool_calls"] = [{"id": "c1", "type": "function", "function": {"name": "moveTo", "arguments": "{}"}}]
    out = hw.cap_old_reply_chars(h, 1200)
    assert out[2]["content"] == h[2]["content"]
    assert out[4]["content"] == h[4]["content"]
    assert out[6]["tool_calls"] == h[6]["tool_calls"] and len(out[6]["content"]) <= 1200 + len(hw.CUT_MARK)


def test_a_history_with_nothing_over_the_limit_the_off_switch_and_a_bad_input_return_the_same_list():
    h = _history([900, 900, 900, 900])
    assert hw.cap_old_reply_chars(h, 1200) is h
    big = _history([2400, 2400, 2400, 2400])
    assert hw.cap_old_reply_chars(big, 0) is big
    assert hw.cap_old_reply_chars("not a list", 1200) == "not a list"


def test_the_cut_is_the_same_each_turn_so_a_reply_that_ages_out_changes_once():
    a = hw.cap_old_reply_chars(_history([2400, 2400, 2400, 2400]), 1200)
    b = hw.cap_old_reply_chars(_history([2400, 2400, 2400, 2400, 700]), 1200)
    assert [m["content"] for m in a if m["role"] == "assistant"][:2] == [m["content"] for m in b if m["role"] == "assistant"][:2]


def test_the_live_turn_applies_it_right_after_the_row_window():
    src = inspect.getsource(agent_loop)
    assert src.index("cap_sent_rows(messages") < src.index("cap_old_reply_chars(messages")


def test_a_cut_after_a_closing_quote_keeps_the_quote_and_never_ends_inside_a_word_a_fence_or_bold():
    quoted = ('He leaned in. "I trust you." ' * 60)
    out = hw.cap_old_reply_chars([{"role": "assistant", "content": quoted}, {"role": "assistant", "content": "a"}, {"role": "assistant", "content": "b"}], 1200)
    assert out[0]["content"].endswith('"I trust you."' + hw.CUT_MARK)
    nospace = ("word " * 400)
    c = hw.cap_old_reply_chars([{"role": "assistant", "content": nospace}, {"role": "assistant", "content": "a"}, {"role": "assistant", "content": "b"}], 1200)[0]["content"]
    assert c.endswith("word" + hw.CUT_MARK)
    fenced = "x. " * 350 + "```\n" + "code " * 200
    f = hw.cap_old_reply_chars([{"role": "assistant", "content": fenced}, {"role": "assistant", "content": "a"}, {"role": "assistant", "content": "b"}], 1200)[0]["content"]
    assert f.count("```") % 2 == 0
    bold = "x. " * 380 + "**loud " + "y " * 100
    b = hw.cap_old_reply_chars([{"role": "assistant", "content": bold}, {"role": "assistant", "content": "a"}, {"role": "assistant", "content": "b"}], 1200)[0]["content"]
    assert b.count("**") % 2 == 0


def test_the_newest_two_are_counted_over_every_assistant_row_even_a_protected_one_or_a_tool_call_row():
    h = _history([2400, 2400, 2400, 2400])
    h[8]["_protected"] = True
    out = hw.cap_old_reply_chars(h, 1200)
    assert len(out[8]["content"]) == 2400 and len(out[6]["content"]) == 2400
    assert len(out[4]["content"]) <= 1200 + len(hw.CUT_MARK)

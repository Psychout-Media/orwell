"""ORW-1491: the sent transcript is a bounded window of the newest raw rows; the stored history is never touched."""
import copy
import inspect

from src import agent_loop
from src import orwell_history_window as hw
from src.model_context import estimate_tokens
from src.settings import DEFAULT_SETTINGS


def _history(n_exchanges, with_story=True):
    msgs = [{"role": "system", "content": "GM prompt " + "x" * 200}]
    if with_story:
        msgs.append({"role": "system", "content": "[Story so far] days one to three " + "y" * 200})
    for i in range(n_exchanges):
        msgs.append({"role": "user", "content": f"player line {i} " + "u" * 60})
        msgs.append({"role": "assistant", "content": f"narration {i} " + "n" * 1800})
    msgs.append({"role": "user", "content": "the current message"})
    return msgs


def test_the_default_is_sixty_rows_and_on():
    assert DEFAULT_SETTINGS["history_window_rows"] == 60
    assert hw.DEFAULT_ROWS == 60


def test_the_sent_size_is_flat_past_the_window_but_grows_without_it():
    sizes = {n: estimate_tokens(hw.cap_sent_rows(_history(n), 60)) for n in (40, 80, 160, 320)}
    assert max(sizes[80], sizes[160], sizes[320]) - min(sizes[80], sizes[160], sizes[320]) < 400, "past the window the sent size stops growing"
    uncapped = {n: estimate_tokens(_history(n)) for n in (80, 320)}
    assert uncapped[320] > 3 * uncapped[80] * 0.9, "without the window the same history keeps growing"
    assert sizes[320] < uncapped[320] / 3


def test_system_rows_the_story_and_the_current_message_always_stay_and_the_run_opens_on_a_player_row():
    h = _history(100)
    h.insert(5, {"role": "user", "content": "PINNED active document", "_protected": True})
    out = hw.cap_sent_rows(h, 60)
    assert [m["content"][:10] for m in out if m["role"] == "system"] == ["GM prompt ", "[Story so "]
    assert any(m.get("_protected") and m["content"] == "PINNED active document" for m in out), "a protected row far outside the window stays"
    assert out[-1]["content"] == "the current message"
    convo = [m for m in out if m["role"] != "system" and not m.get("_protected")]
    assert convo[0]["role"] == "user" and len(convo) <= 60
    assert convo[-2]["content"].startswith("narration 99")


def test_a_history_inside_the_window_and_the_off_switch_return_the_same_list():
    h = _history(10)
    assert hw.cap_sent_rows(h, 60) is h
    big = _history(100)
    assert hw.cap_sent_rows(big, 0) is big, "0 turns the window off: the very same list comes back"


def _call_row(cid):
    return {"role": "assistant", "content": "", "tool_calls": [{"id": cid, "type": "function", "function": {"name": "f", "arguments": "{}"}}]}


def _every_kept_reply_has_its_call(out):
    convo = [m for m in out if m["role"] != "system"]
    for i, m in enumerate(convo):
        if m["role"] == "tool":
            assert i > 0 and any(c["id"] == m["tool_call_id"] for c in (convo[i - 1].get("tool_calls") or [])) or convo[i - 1]["role"] == "tool", f"reply {m['tool_call_id']} lost its call"


def test_the_stored_list_is_not_mutated_and_a_tool_pair_cut_by_the_window_is_not_left_half():
    # the window opens exactly on the reply: 58 rows after the pair + the current message + the reply = 60, so the call row falls outside
    h = _history(40)[:-1]
    h += [_call_row("c1"), {"role": "tool", "tool_call_id": "c1", "content": "done"}]
    for i in range(29):
        h += [{"role": "user", "content": f"later {i}"}, {"role": "assistant", "content": f"told {i}"}]
    h.append({"role": "user", "content": "the current message"})
    before = copy.deepcopy(h)
    out = hw.cap_sent_rows(h, 60)
    assert h == before, "the caller's list is untouched"
    assert len(out) < len(h)
    assert not any(m["role"] == "tool" and m["tool_call_id"] == "c1" for m in out), "the reply whose call was cut is not sent alone"
    _every_kept_reply_has_its_call(out)
    # and a pair wholly inside the window is kept whole
    h2 = _history(40)[:-1] + [_call_row("c2"), {"role": "tool", "tool_call_id": "c2", "content": "done"}, {"role": "user", "content": "the current message"}]
    out2 = hw.cap_sent_rows(h2, 60)
    assert any(m["role"] == "tool" and m["tool_call_id"] == "c2" for m in out2) and any(m.get("tool_calls") for m in out2)
    _every_kept_reply_has_its_call(out2)


def test_an_error_returns_the_list_unchanged():
    assert hw.cap_sent_rows(None, 60) is None
    # longer than the window, with a non-dict row that reaches the sanitiser and makes it raise: the original list comes back
    bad = [{"role": "user", "content": str(i)} for i in range(100)] + [5]
    assert hw.cap_sent_rows(bad, 60) is bad


def test_the_agent_loop_applies_it_to_game_turns_before_the_token_trim():
    src = inspect.getsource(agent_loop)
    i = src.index("cap_sent_rows(messages")
    assert src.index("soft_budget = int(get_setting(\"agent_input_token_budget\"") > i
    assert 'get_setting("history_window_rows", 60)' in src
    assert src.rfind('game_mode in (True, "game")', 0, i) > i - 400, "only a game turn is windowed"

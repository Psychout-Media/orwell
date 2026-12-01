"""ORW-1363 (class ORW-1359, rows 12 and 13): two log-only measurements for the season report. Counts only, never text."""
import logging

from src.context_compactor import trim_for_context
from src.llm_core import _sanitize_llm_messages

_SECRET = "an invented line only the player said"


def _measure(caplog):
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith("[measure]")]


def test_a_blank_assistant_row_that_merges_two_player_turns_is_counted_without_text(caplog):
    caplog.set_level(logging.INFO)
    out = _sanitize_llm_messages([
        {"role": "user", "content": "first " + _SECRET},
        {"role": "assistant", "content": "  "},
        {"role": "user", "content": "second line"},
    ])
    assert len(out) == 1  # behaviour unchanged: still one merged turn
    lines = _measure(caplog)
    assert lines == ["[measure] blank_assistant_row_merged_player_turns count=1"]
    assert _SECRET not in caplog.text


def test_ordinary_alternating_history_is_not_counted(caplog):
    caplog.set_level(logging.INFO)
    _sanitize_llm_messages([
        {"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}, {"role": "user", "content": "c"},
    ])
    assert _measure(caplog) == []


def test_two_player_lines_with_no_blank_row_between_are_not_counted_as_a_blank_row_merge(caplog):
    caplog.set_level(logging.INFO)
    _sanitize_llm_messages([{"role": "user", "content": "a"}, {"role": "user", "content": "b"}])
    assert _measure(caplog) == []


def test_dropping_the_oldest_turns_for_size_is_counted_with_how_many(caplog):
    caplog.set_level(logging.INFO)
    msgs = [{"role": "system", "content": "house rules"}]
    for i in range(30):
        msgs.append({"role": "user" if i % 2 == 0 else "assistant", "content": ("word " * 200) + _SECRET})
    msgs.append({"role": "user", "content": "now"})
    out = trim_for_context(msgs, 3000, reserve_tokens=200, preserve_system=True)
    assert len(out) < len(msgs)
    lines = _measure(caplog)
    assert len(lines) == 1 and lines[0].startswith("[measure] oldest_turns_dropped_from_transcript count=")
    assert int(lines[0].rsplit("=", 1)[1]) >= 1
    assert _SECRET not in "\n".join(lines)


def test_a_prompt_that_fits_logs_no_measurement(caplog):
    caplog.set_level(logging.INFO)
    trim_for_context([{"role": "system", "content": "s"}, {"role": "user", "content": "hi"}], 8000, preserve_system=True)
    assert _measure(caplog) == []

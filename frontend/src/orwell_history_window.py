"""ORW-1491: a bounded window on the raw transcript rows SENT to the narrator (stored history is never touched).

The engine's own prompt is flat over a played season (measured, 3000 messages); what grew about 550 tokens per narrated turn was the transcript. Day-condense (ORW-271) folds CLOSED days
into one ``[Story so far]`` message, but every row of the current in-game day stays raw, and a lingering day is many narrated turns, so the sent prompt ramped until the 90-row
history ceiling. This keeps the newest ``rows`` conversation rows of the sent list (system rows, protected rows and the ``[Story so far]`` message always stay; the newest row, the
player's current message, always stays) and starts the kept run on a player row so no tool reply or half-exchange leads it. ``rows`` <= 0 turns it off. Fail-soft: any error returns the
list unchanged.
"""
from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

DEFAULT_ROWS = 60  # 30 exchanges; the setting ``history_window_rows`` overrides it, 0 = off
DEFAULT_ROW_CHARS = 0  # OFF by default (ORW-1491: a kit week read more plain lines with it on; 1200 was the value tried); ORW-1491: an older narrator reply is sent at most this long; the setting ``history_row_chars`` overrides it, 0 = off
KEEP_WHOLE_REPLIES = 2  # the newest two narrator replies are always sent whole (the style anchor, and what a repeat is judged against)
CUT_MARK = " […]"


def cap_sent_rows(messages: list, rows: int) -> list:
    try:
        rows = int(rows or 0)
        if rows <= 0 or not isinstance(messages, list):
            return messages
        convo = [i for i, m in enumerate(messages) if isinstance(m, dict) and m.get("role") != "system" and not m.get("_protected")]
        if len(convo) <= rows:
            return messages
        keep = set(convo[-rows:])
        # the kept run must open on a player row: walk forward past assistant / tool rows that lost their opener
        first = sorted(keep)
        while first and messages[first[0]].get("role") != "user" and len(first) > 1:
            keep.discard(first.pop(0))
        out = [m for i, m in enumerate(messages) if i in keep or i not in set(convo)]
        if len(out) >= len(messages):
            return messages
        from src.context_compactor import _sanitize_tool_messages
        return _sanitize_tool_messages(out)
    except Exception as e:  # failsoft-ok: the window is a saving, never a gate (the list is sent as it was)
        logger.warning("[history-window] skipped: %s", e)
        return messages


_SENTENCE_END = re.compile(r"""[.!?]+["'”’)\]*_]*(?=\s)|\n\n""")


def _cut_text(text: str, chars: int) -> str:
    """The text cut to about ``chars``: at the last sentence end (its closing quote kept) past 60% of the limit, else at the last space; an unclosed code fence or bold mark at the end is dropped."""
    head = text[:chars]
    ends = [mm.end() for mm in _SENTENCE_END.finditer(head)]
    if ends and ends[-1] >= int(chars * 0.6):
        head = head[: ends[-1]]
    else:
        sp = head.rfind(" ")
        if sp >= int(chars * 0.6):
            head = head[:sp]
    if head.count("```") % 2:
        head = head[: head.rfind("```")]
    if head.count("**") % 2:
        head = head[: head.rfind("**")]
    return head.rstrip()


def cap_old_reply_chars(messages: list, chars: int, keep_whole: int = KEEP_WHOLE_REPLIES) -> list:
    """ORW-1491: the narrator's own older replies are the bulk of the sent transcript (500-2400 chars each, ~25k of ~28k at the window's edge). Every assistant reply except the
    newest ``keep_whole`` is cut to about ``chars``, at the last sentence end past 60% of the limit (else at the limit), and ends with a short mark. Only the sent copy changes (the
    rows are copied, never edited in place); protected rows, tool-call structure and non-text content are left alone. ``chars`` <= 0 turns it off. Fail-soft: any error returns the list unchanged."""
    try:
        chars = int(chars or 0)
        if chars <= 0 or not isinstance(messages, list):
            return messages
        assistant = [i for i, m in enumerate(messages) if isinstance(m, dict) and m.get("role") == "assistant"]
        old = assistant[:-keep_whole] if keep_whole > 0 else assistant  # the newest replies are chosen over every assistant row, then the cut-eligible ones are filtered
        out = None
        for i in old:
            m = messages[i]
            text = m.get("content")
            if m.get("_protected") or not isinstance(text, str) or len(text) <= chars + len(CUT_MARK):
                continue
            cut = _cut_text(text, chars)
            if out is None:
                out = list(messages)
            out[i] = {**m, "content": cut + CUT_MARK}
        return messages if out is None else out
    except Exception as e:  # failsoft-ok: the cut is a saving, never a gate (the list is sent as it was)
        logger.warning("[history-row-cap] skipped: %s", e)
        return messages

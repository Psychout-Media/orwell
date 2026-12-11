"""ORW-1491: a bounded window on the raw transcript rows SENT to the narrator (stored history is never touched).

The engine's own prompt is flat over a played season (measured, 3000 messages); what grew about 550 tokens per narrated turn was the transcript. Day-condense (ORW-271) folds CLOSED days
into one ``[Story so far]`` message, but every row of the current in-game day stays raw, and a lingering day is many narrated turns, so the sent prompt ramped until the 90-row
history ceiling. This keeps the newest ``rows`` conversation rows of the sent list (system rows, protected rows and the ``[Story so far]`` message always stay; the newest row, the
player's current message, always stays) and starts the kept run on a player row so no tool reply or half-exchange leads it. ``rows`` <= 0 turns it off. Fail-soft: any error returns the
list unchanged.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

DEFAULT_ROWS = 60  # 30 exchanges; the setting ``history_window_rows`` overrides it, 0 = off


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

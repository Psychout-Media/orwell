"""ORW-734b / ORW-854 (moved here by ORW-1248): did the PLAYER's own message name the Diary Room? A pure text check on the player's words.

It lived in `agent_loop` beside the player-move belt, which ORW-1248 removed; the Diary Room move guard (`tool_implementations.diary_room_move_refusal`) still needs it, so it sits in a neutral module that
imports nothing from the loop.
"""
from __future__ import annotations

import re

from src.house_rooms import themed_rooms_in as _themed_rooms_in

_DIARY_NAMED_RE = re.compile(r"\b(?:diary|booth|confessional|on\s+the\s+record|dr)\b", re.IGNORECASE)


def player_named_diary_room(last_user, room_names=None) -> bool:
    """Did the player's message name the Diary Room (its plain words, or this season's themed name)?"""
    text = str(last_user or "")
    if _DIARY_NAMED_RE.search(text):
        return True
    return "diary-room" in _themed_rooms_in(text, room_names)

"""ORW-1360: ONE-TIME, READ-ONLY audit helper (never run automatically, never writes).

Before ORW-1355 a completed game reply could be stored as its last paragraph, the head going to `metadata.thinking`. Given a database file, `find_tail_only_rows` lists the assistant rows of
game sessions (a session holding any row stamped phase game or casting) whose hidden-thinking field is non-empty, so content is shorter than content plus thinking: candidates for a reply stored
as its tail. An operator counts them; there is no repair here. The text itself is not returned, only ids and lengths."""
import json
import sqlite3
from typing import Dict, List

_GAME_PHASES = ("game", "casting")


def find_tail_only_rows(db_path: str) -> List[Dict]:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = con.execute("select id, session_id, role, content, metadata from chat_messages order by session_id, rowid").fetchall()
    finally:
        con.close()
    parsed = []
    game_sessions = set()
    for rid, sid, role, content, raw in rows:
        try:
            md = json.loads(raw) if raw else {}
        except (TypeError, ValueError):
            md = {}
        if not isinstance(md, dict):
            md = {}
        if md.get("phase") in _GAME_PHASES:
            game_sessions.add(sid)
        parsed.append((rid, sid, role, content or "", md))
    out = []
    for rid, sid, role, content, md in parsed:
        thinking = md.get("thinking")
        if sid in game_sessions and role == "assistant" and isinstance(thinking, str) and thinking.strip():
            whole = len(content) + len(thinking)
            if len(content) < whole:
                out.append({"id": rid, "session_id": sid, "content_chars": len(content), "thinking_chars": len(thinking), "whole_chars": whole})
    return out

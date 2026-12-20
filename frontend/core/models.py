# core/models.py
"""
Pure data models — no database logic, no side effects.

These are simple datacontainers. All persistence is handled by SessionManager.
"""

import json
from dataclasses import dataclass
from typing import Dict, List, Any, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from .session_manager import SessionManager

# Module-level session manager reference (set at app startup)
_session_manager: Optional["SessionManager"] = None


def set_session_manager(manager: "SessionManager"):
    """Set the global session manager reference."""
    global _session_manager
    _session_manager = manager


# ORW-187 - the persisted transcript keeps the FULL engine result of a few read tools in `tool_events[].engine_result` for ADMIN investigation only. Every non-admin serializer
# (the history routes, `ChatMessage.to_dict`, the SSE `metrics` event, the provider context) goes through `public_metadata`, which keeps ONLY these tool-event fields (a whitelist,
# so a new admin-only field is private by default). The admin transcript export reads the stored metadata directly and is the only reader of `engine_result`.
PUBLIC_TOOL_EVENT_FIELDS = frozenset({
    "round", "tool", "command", "output", "exit_code", "error",
    "image_url", "image_id", "image_prompt", "image_model", "image_size", "image_quality",
    "doc_id", "doc_title", "diff",
})


def public_tool_events(events: Any) -> list:
    """Whitelist each tool event down to its public fields. Server-written tool events are always a list of dicts, so anything else
    (a dict, a string, a non-dict entry) can only be client-supplied and is dropped, never passed through (review of #2248: a non-list
    `tool_events` used to reach storage unchanged and the admin export, carrying a forged `engine_result`)."""
    if not isinstance(events, list):
        return []
    return [{k: v for k, v in e.items() if k in PUBLIC_TOOL_EVENT_FIELDS} for e in events if isinstance(e, dict)]


# ORW-482 - metadata keys only the ADMIN transcript export may read: the engine results of calls the front end made itself (the forced casting finalize). Dropped by `public_metadata` and never client-writable.
# ORW-1718 - `held_round_texts`: a held reply's per-round split (the player was shown it as one block; the row's `round_texts` hold that block), kept for the transcript readers.
# ORW-1720 - `held_from_round`: the round where a casting hand-off turn's hold armed (the rounds before it streamed live; `held_round_texts` is read against it).
ADMIN_ONLY_METADATA_KEYS = frozenset({"admin_engine_results", "held_round_texts", "held_from_round"})


def public_metadata(metadata: Any) -> Any:
    """A copy of message `metadata` that is safe for a non-admin reader: `tool_events` are whitelisted and the admin-only keys are dropped. The stored metadata is never mutated.
    Also the INBOUND sanitizer: a client-supplied `engine_result` (or `admin_engine_results`) can never be stored (`add_message`)."""
    if not isinstance(metadata, dict):
        return metadata
    if "tool_events" not in metadata and not (ADMIN_ONLY_METADATA_KEYS & metadata.keys()):
        return metadata
    out = {k: v for k, v in metadata.items() if k not in ADMIN_ONLY_METADATA_KEYS}
    if "tool_events" in out:
        out["tool_events"] = public_tool_events(metadata.get("tool_events"))
    return out


# ORW-1654 - the per-message model tags are infrastructure details (which model/provider served a turn). In the game build only an admin (or the sole local user of an
# unconfigured single-user install) reads them; a player's client gets rows without them. The client treats a missing tag as "no label" (it falls back to the session's model name).
OPERATOR_METADATA_KEYS = frozenset({"model", "requested_model"})


def viewer_metadata(metadata: Any, *, admin: bool) -> Any:
    """`public_metadata` plus, for a non-admin viewer, the operator-only model tags removed. The ONE strip every player-facing history path shares; storage is never mutated.
    The caller decides `admin` per request (`viewer_sees_operator_details`)."""
    out = public_metadata(metadata)
    if admin or not isinstance(out, dict) or not (OPERATOR_METADATA_KEYS & out.keys()):
        return out
    return {k: v for k, v in out.items() if k not in OPERATOR_METADATA_KEYS}


_OPERATOR_STREAM_TYPES = frozenset({"metrics", "model_actual", "model_info"})


def viewer_stream_chunk(chunk: Any, *, admin: bool) -> Any:
    """ORW-1657: the LIVE counterpart of `viewer_metadata`. One SSE chunk (`data: {...}\n\n`) of a chat turn for a viewer: for a non-admin the operator-only model tags are removed from the events that carry them
    (`metrics` (inside `data`), `model_actual`, `model_info`) and a `fallback` notice is dropped (returns None: the caller yields nothing); every other chunk, and every chunk for an admin, passes through byte for byte. The run buffer behind the live stream, the mirror and the resume replay is
    built from the same chunks, so one strip here covers all three. The client reads a missing tag as "no label" and falls back to the session's model name."""
    if admin or not isinstance(chunk, str) or not chunk.startswith("data: {") or "model" not in chunk:
        return chunk
    try:
        ev = json.loads(chunk[6:].strip())
    except (ValueError, TypeError):
        return chunk
    if isinstance(ev, dict) and ev.get("type") == "fallback":
        return None  # ORW-1668: "the chosen model failed, another answered" is machinery: a player is told nothing of it (the reply itself still arrives)
    if not isinstance(ev, dict) or ev.get("type") not in _OPERATOR_STREAM_TYPES:
        return chunk
    ev = {k: v for k, v in ev.items() if k not in OPERATOR_METADATA_KEYS}
    if isinstance(ev.get("data"), dict):
        ev["data"] = {k: v for k, v in ev["data"].items() if k not in OPERATOR_METADATA_KEYS}
    return f"data: {json.dumps(ev)}\n\n"


def viewer_sees_operator_details(request: Any) -> bool:
    """ORW-1653/1654: True when the viewer may see infrastructure details: the non-game build, an admin, or the sole local user of an unconfigured single-user install."""
    from src.settings import game_build_enabled
    from src.tool_security import owner_is_admin_or_single_user
    return (not game_build_enabled()) or owner_is_admin_or_single_user(getattr(getattr(request, "state", None), "current_user", None))


# Server-owned metadata keys a CLIENT may never write (they feed the admin forensic ledger): dropped from any client-supplied metadata merge.
SERVER_OWNED_METADATA_KEYS = frozenset({"tool_events", "admin_engine_results"})


def client_metadata_update(update: Any) -> dict:
    """The part of a client-supplied metadata UPDATE that may be merged into a stored message: everything except the server-owned keys (`tool_events`, hence `engine_result`).
    A non-dict update merges nothing."""
    if not isinstance(update, dict):
        return {}
    return {k: v for k, v in update.items() if k not in SERVER_OWNED_METADATA_KEYS}


def current_season_rows(history):
    """ORW-1051: the rows of the NEWEST season in a chat: from the newest row stamped `metadata.season_start` to the end
    (the whole list when no row carries the stamp). The older rows stay stored and viewable; only prompt-side readers
    (the narrator's window, the day summaries, the week-chapter check) use this slice. Works on ChatMessage or dict rows."""
    rows = list(history or [])
    for i in range(len(rows) - 1, -1, -1):
        m = rows[i]
        md = (m.get("metadata") if isinstance(m, dict) else getattr(m, "metadata", None)) or {}
        if isinstance(md, dict) and md.get("season_start"):
            return rows[i:]
    return rows


@dataclass
class ChatMessage:
    """A single chat message."""
    role: str
    content: str
    metadata: Optional[Dict[str, Any]] = None
    # #1785: client-provided optimistic id for idempotent dedup / outbox confirm
    client_msg_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dict for API responses AND the provider context (`Session.get_context_messages`).
        The metadata is the PUBLIC projection: admin-only fields (ORW-187 `engine_result`) never leave through here."""
        result = {"role": self.role, "content": self.content}
        if self.metadata:
            result["metadata"] = public_metadata(self.metadata)
        return result

    def get(self, key: str, default=None):
        """Dict-like access for compatibility."""
        return getattr(self, key, default)


@dataclass
class Session:
    """A chat session — pure data container."""
    id: str
    name: str
    endpoint_url: str
    model: str
    rag: bool = False
    archived: bool = False
    headers: Optional[Dict[str, str]] = None
    history: List[ChatMessage] = None
    owner: Optional[str] = None
    is_important: bool = False
    message_count: int = 0

    def __post_init__(self):
        if self.history is None:
            self.history = []
        if self.headers is None:
            self.headers = {}

    def add_message(self, message: ChatMessage):
        """
        Add a message to this session.

        Delegates to SessionManager for persistence if available,
        otherwise just appends to history.
        """
        # A client RETRY (a dropped stream, then a resend with the SAME clientMsgId) must adopt the line that is already recorded, never append a second copy: the duplicate would show twice in
        # /api/history AND reach the narrator's context as a repeated player line. The persisted row was already adopted by the idempotent-replay branch of the persister.
        existing = self.find_user_by_client_msg_id(message)
        if existing is not None:
            if existing.metadata:
                message.metadata = {**(message.metadata or {}), **{k: v for k, v in existing.metadata.items() if k in ("_db_id", "_seq")}}
            return
        self.history.append(message)
        self.message_count = len(self.history)

        # Delegate to session manager for persistence
        if _session_manager:
            _session_manager._persist_message(self.id, message)

    def find_user_by_client_msg_id(self, message: "ChatMessage") -> "Optional[ChatMessage]":
        """The already-recorded USER line with this message's clientMsgId, or None (a different id, no id, or a non-user role always appends)."""
        cid = message.client_msg_id or (message.metadata or {}).get("client_msg_id")
        if not cid or message.role != "user":
            return None
        for m in reversed(self.history):
            if m.role == "user" and (m.client_msg_id == cid or (m.metadata or {}).get("client_msg_id") == cid):
                return m
        return None

    def get_context_messages(
        self, exclude_phases: Optional[set] = None,
        exclude_pre_game: bool = False,
        current_season_only: bool = True,
    ) -> List[Dict[str, Any]]:
        """Get messages in format for LLM API.

        Slash-command / setup replies are persisted to history so they render
        in the transcript, but they are UI chatter (e.g. ``/setup ...`` and its
        status lines) the user never meant as conversation. They carry
        ``metadata.source == "slash"``; exclude them here so they never reach
        the model. Display/history-load paths use the raw ``history`` and are
        unaffected.

        ``exclude_phases`` is the Vault-Wall scope for the in-game narrator
        (casting-leak fix). The pre-game casting interview (0050) is an OOC,
        producer-level channel — like the Diary Room, it has NO in-game pathway
        to any NPC's knowledge. Those turns are persisted with
        ``metadata.phase == "casting"`` (so the player still SEES them in
        scrollback — one continuous conversation), but once a season is live the
        in-game narration context EXCLUDES them so the model cannot leak the
        player's private casting strategy/OOC reads to the houseguests. The model
        cannot leak what it never receives. Pass ``{"casting"}`` on a live-game
        turn; display/history paths use raw ``history`` and are unaffected.

        ``exclude_pre_game`` (#530 — STRUCTURAL casting-leak guard) makes the
        exclusion independent of every casting turn being individually stamped.
        The per-message ``phase == "casting"`` stamp can MISS (the finalize
        boundary computes ``game_active`` once at turn-start; a turn persisted
        without the stamp would otherwise leak). When the season is live, live
        play turns are stamped ``phase == "game"`` — the season-start boundary.
        With ``exclude_pre_game=True`` we drop EVERY turn before the first
        ``"game"``-stamped turn (the boundary, by sequence) that is not itself a
        live turn — so any UNSTAMPED pre-game turn is treated as casting and
        excluded structurally, even if its ``"casting"`` stamp was never written.

        ``current_season_only`` (ORW-718): a game reset keeps the chat, so an earlier season's rows sit above the new
        season's casting interview. The line that opens the new season carries ``metadata.season_start``; with this
        flag the context starts at the NEWEST such line, so no earlier season's names reach the model. No marker
        (the common case) leaves the context exactly as before.

        ORW-1206: ON BY DEFAULT. Every reader that hands this list to a model (the narrator, the memory and skill
        extractors, the background-job continuation, the session-to-session ask) gets the current season only; a
        caller that needs every stored row (a fork copies the chat by position) passes ``current_season_only=False``.
        """
        return [m.to_dict() for m in self.context_rows(exclude_phases, exclude_pre_game, current_season_only)]

    def context_rows(
        self, exclude_phases: Optional[set] = None,
        exclude_pre_game: bool = False,
        current_season_only: bool = True,
    ) -> List["ChatMessage"]:
        """The rows `get_context_messages` hands the model (same selection, ChatMessage objects, nothing copied or serialised). ORW-1765: the one place the narrator's scope is decided, so a reader
        that wants the rows themselves (the reply-digest memo) can never drift from the prompt's own selection."""
        phases = exclude_phases or set()
        history = self.history
        if current_season_only:
            history = current_season_rows(history)
        # #530: the season-start boundary = the first live ("game") turn. Everything in scroll
        # order before it is pre-game (casting / OOC setup), regardless of whether each turn got
        # its per-message stamp. Index-based so it survives a stamp miss AND a DB reload.
        boundary = -1
        if exclude_pre_game:
            for i, msg in enumerate(history):
                if (msg.metadata or {}).get("phase") == "game":
                    boundary = i
                    break
        result: List["ChatMessage"] = []
        for i, msg in enumerate(history):
            md = msg.metadata or {}
            if md.get("source") == "slash":
                continue
            if phases and md.get("phase") in phases:
                continue
            # Structural pre-game cut: before the live boundary, keep ONLY turns already marked
            # as live ("game"); drop everything else (stamped-casting AND unstamped pre-game).
            if exclude_pre_game and boundary >= 0 and i < boundary and md.get("phase") != "game":
                continue
            result.append(msg)
        return result

    def get(self, key: str, default=None):
        """Dict-like access for compatibility."""
        return getattr(self, key, default)

"""ORW-1274 (TC-0.15): what each turn RECORDED, kept beside the shown reply so the offline classifier can test the new facts the reply introduced against it.

One JSON line per event in ``<DATA_DIR>/turn-records.jsonl`` (``ORWELL_TURN_RECORDS_FILE`` overrides): ``{"ts", "m": the engine's message id for the turn, "t": "reply", "text"}`` for the shown reply (once per
message id) and ``{"ts", "m", "t": "rec", "kind", "text"}`` for each item an engine door ACCEPTED (``room-detail``: room canon; ``biography``: a houseguest's own life; ``commitment``: the open ledger, a
promise, plan, offer, invitation or claim). Shown text and the free text the engine accepted: nothing from the Vault. Bounded (a file over MAX_BYTES moves to ``.1``, replacing the older one).
``ORWELL_TURN_RECORDS=0`` turns it off. Nothing here can affect a turn: every failure is swallowed."""
from __future__ import annotations

import json
import os
import threading
import time
from typing import Any

MAX_BYTES = 4 * 1024 * 1024
TEXT_MAX = 2400
RECORD_MAX = 240
KINDS = ("room-detail", "biography", "commitment")
_LOCK = threading.Lock()
_LAST_REPLY: dict = {}


def enabled() -> bool:
    return os.environ.get("ORWELL_TURN_RECORDS", "1") != "0"


def path() -> str:
    p = os.environ.get("ORWELL_TURN_RECORDS_FILE")
    if p:
        return p
    from src.constants import DATA_DIR
    return os.path.join(DATA_DIR, "turn-records.jsonl")


def _append(entry: dict) -> None:
    p = path()
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    with _LOCK:
        try:
            if os.path.getsize(p) > MAX_BYTES:
                os.replace(p, p + ".1")
        except OSError:
            pass
        with open(p, "a", encoding="utf-8") as fh:
            fh.write(line)


def _mid(owner: Any) -> str | None:
    from src import orwell_engine as _oe
    return _oe.noted_message_id(owner)


def note_reply(owner: Any, text: Any) -> None:
    """The shown reply of this turn, once per message id."""
    try:
        if not enabled() or not isinstance(text, str) or not text.strip():
            return
        mid = _mid(owner)
        if not mid or _LAST_REPLY.get(owner or "") == mid:
            return
        if len(_LAST_REPLY) > 2000:
            _LAST_REPLY.clear()
        _LAST_REPLY[owner or ""] = mid
        _append({"ts": round(time.time(), 3), "m": mid, "t": "reply", "text": text.strip()[:TEXT_MAX]})
    except Exception:  # failsoft-ok: turn-records (a log line is never worth a turn)
        pass


def note_record(owner: Any, kind: str, text: Any) -> None:
    """One item an engine door accepted this turn."""
    try:
        if not enabled() or kind not in KINDS or not isinstance(text, str) or not text.strip():
            return
        mid = _mid(owner)
        if not mid:
            return
        _append({"ts": round(time.time(), 3), "m": mid, "t": "rec", "kind": kind, "text": text.strip()[:RECORD_MAX]})
    except Exception:  # failsoft-ok: turn-records
        pass


def read(max_lines: int = 20000) -> list:
    """The events as written, oldest first (a bounded tail; a malformed line is skipped)."""
    out: list = []
    try:
        with open(path(), "r", encoding="utf-8") as fh:
            lines = fh.readlines()[-max_lines:]
    except OSError:
        return out
    for ln in lines:
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("t") in ("reply", "rec") and isinstance(e.get("m"), str):
            out.append(e)
    return out

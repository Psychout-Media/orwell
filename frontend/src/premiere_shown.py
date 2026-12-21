"""ORW-1574: which premiere entrances and toasts a reply the player was shown has already voiced, kept on disk. It was process memory only, so a restart mid-premiere (any update) told the narrator that
nobody had been shown and the entrances came round again. Names the player has already read: nothing hidden. Small JSON under ``DATA_DIR``, written atomically; every call is fail-soft."""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from core.atomic_io import atomic_write_json
from src.constants import DATA_DIR

PATH = Path(DATA_DIR) / "orwell_premiere_shown.json"
_LOCK = threading.Lock()
logger = logging.getLogger(__name__)
_WRITER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="premiere-shown")  # one writer: saves land in the order they were asked


def _read() -> dict:
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception as e:
        logger.warning("[orwell] premiere-shown record unreadable: %s", e)
        return {}


def load(key: str) -> dict:
    """{"named": [...], "shown": [...], "toast": [...]} for this player, or {}."""
    entry = _read().get(str(key))
    return entry if isinstance(entry, dict) else {}


def save(key: str, named, shown, toast) -> None:
    entry = {"named": sorted(named or ()), "shown": sorted(shown or ()), "toast": list(toast or ())}
    try:
        with _LOCK:
            data = _read()
            if data.get(str(key)) == entry or not (any(entry.values()) or str(key) in data):
                return
            data[str(key)] = entry
            atomic_write_json(str(PATH), data)
    except Exception as e:
        logger.warning("[orwell] premiere-shown record not saved: %s", e)


async def save_async(key: str, named, shown, toast) -> None:
    """ORW-1461: `save` off the event loop. The entry is built from the arguments NOW (on the loop) and handed to the one writer
    thread, so a later edit of the caller's sets cannot change what is written, and two saves always land in call order. Finished
    before this returns."""
    entry = (key, tuple(named or ()), tuple(shown or ()), tuple(toast or ()))
    await asyncio.get_running_loop().run_in_executor(_WRITER, save, *entry)


def drop(key: str) -> None:
    try:
        with _LOCK:
            data = _read()
            if data.pop(str(key), None) is not None:
                atomic_write_json(str(PATH), data)
    except Exception as e:
        logger.warning("[orwell] premiere-shown record not cleared: %s", e)

"""ORW-1250 (turn-contract step 5, R2) - the FRONT-END half of the one recorder door.

After a reply has been SHOWN, ONE small constrained extraction asks a utility model for both kinds of open texture the narration newly stated: open-ledger items (a promise, plan, offer, invitation, claim) and standing
room details. The cleaned items are handed to the engine in ONE call, ``recordTexture({messageId, items})``, with the id the engine heard for the player's message (stashed by ``note_player_message``). The engine
re-validates every item and records at most once per message id.

It REUSES the older belts' prompts, fences and validators (``orwell_open_ledger``: ``_system_prompt``, ``clean_entries``, ``grounding``; ``orwell_room_canon``: ``_SYSTEM``, ``clean_features``) and does not replace them:
they keep running until a later slice removes them. Hard rules: OFF by default (``ORWELL_RECORD_TEXTURE``, and the Show Brief flag), strictly a no-op when off, on an out-of-character aside, with no message id, or with
nothing extracted; best-effort and fail-soft (never an error to the player); invents nothing; the belt is counted (``record-texture``) only when the engine ACCEPTED at least one item.
"""
from __future__ import annotations

import logging
from typing import Awaitable, Callable, Optional

logger = logging.getLogger(__name__)

LlmFn = Callable[[list], Awaitable[str]]
WriteFn = Callable[[str, list], Awaitable[dict]]

_FEATURES_ADDENDUM = (
    ' ALSO put in the SAME JSON object "features":["<a short noun phrase>"], the STANDING physical details of the room where the scene ENDS: '
    "ONLY a decor item or a loose everyday object the narration newly placed there; never what a person does, says or feels, events, plans, secrets, places, devices or numbers; "
    '[] when unsure.'
)


def _system(player: bool) -> str:
    from src import orwell_open_ledger as _ol
    return _ol._system_prompt(False, player) + _FEATURES_ADDENDUM


async def capture_texture(narration: str, message_id: str, present: list, elsewhere: list, room_id: Optional[str], llm: LlmFn, write: WriteFn,
                          player_message: str = "") -> int:
    """Extract, clean and hand over one shown reply's texture. Returns how many items the engine ACCEPTED. Never raises."""
    try:
        from src import orwell_open_ledger as _ol
        from src import orwell_room_canon as _rc
        people = [p for p in present if isinstance(p, dict) and isinstance(p.get("id"), str) and p["id"]]
        away = [p for p in elsewhere if isinstance(p, dict) and isinstance(p.get("id"), str) and p["id"]]
        if not message_id or len(narration or "") < _ol._MIN_NARRATION_CHARS:
            return 0
        roster = "\n".join(f"- {p['id']}: {str(p.get('name') or 'someone')[:60]}" for p in people) or "- (nobody is in the player's room)"
        user = f"PRESENT:\n{roster}\n(the player is: player)\n"
        if away:
            user += "\nELSEWHERE:\n" + "\n".join(f"- {p['id']}: {str(p.get('name') or 'someone')[:60]}" for p in away[:15]) + "\n"
        player_text = " ".join(str(player_message or "").split())[:_ol.PLAYER_MESSAGE_MAX_CHARS]
        player_block = f"\nTHE PLAYER'S MESSAGE (the player speaking):\n{player_text}\n" if player_text else ""
        body = (narration or "")[:_ol.NARRATION_MAX_CHARS]
        reply = await llm([
            {"role": "system", "content": _system(bool(player_text))},
            {"role": "user", "content": f"{user}\nTHE NARRATION:\n{body}\n{player_block}\nJSON:"},
        ])
        parsed_ledger = _ol._parse(reply or "")
        parsed_canon = _rc._parse(reply or "")
        items: list = []
        known = {p["id"]: str(p.get("name") or "") for p in people + away}
        entries = _ol.clean_entries(parsed_ledger, {p["id"] for p in people}, known, player_text) if people else []
        mode = _ol.grounding_mode()
        from src import orwell_engine as _oe
        for entry in entries:
            if mode != "off" and mode == "strict" and _ol.grounding(entry["text"], body + ("\n" + player_text if player_text else "")) < _ol.GROUNDING_MIN:
                continue
            items.append({"type": "ledger", "entry": _oe.open_ledger_args(entry)})
        if isinstance(room_id, str) and room_id:
            for feature in _rc.clean_features(parsed_canon):
                items.append({"type": "roomCanon", "entry": {"roomId": room_id, "feature": feature}})
        if not items:
            return 0
        res = await write(message_id, items)
        rows = res.get("results") if isinstance(res, dict) else None
        accepted = sum(1 for r in rows if isinstance(r, dict) and r.get("accepted") is True) if isinstance(rows, list) else 0
        if accepted:
            return accepted
        return 0
    except Exception as e:  # failsoft-ok: texture-capture (fail-soft: texture is enrichment, never the turn; the failure is recorded)
        logger.debug(f"[record-texture] skipped: {e}")
        try:
            from src import log_rings
            log_rings.record_soft_failure("record-texture:capture-failed", e, corrected="the show goes on without it")
        except Exception:  # failsoft-ok: recorder-self
            pass
        return 0


async def after_turn(narration: str, owner, endpoint_url, model, headers, player_message: str = "") -> int:
    """The live hook (called from the agent loop's end-of-turn banking). A strict no-op unless ``ORWELL_RECORD_TEXTURE`` and the Show Brief are on and the engine named a message id for this turn."""
    try:
        from src.settings import record_texture_enabled
        from src.orwell_show_brief import show_brief_enabled
        if not (record_texture_enabled() and show_brief_enabled()):
            return 0
        from src import orwell_engine as _oe
        message_id = _oe.noted_message_id(owner)
        if not message_id:
            return 0
        from src.llm_core import llm_call_async

        wa = await _oe.whereabouts(user=owner)
        present = (wa.get("present") if isinstance(wa, dict) else None) or []
        elsewhere = [p for r in ((wa.get("nearby") if isinstance(wa, dict) else None) or []) if isinstance(r, dict) for p in (r.get("present") or [])]
        room_id = wa.get("room") if isinstance(wa, dict) else None

        async def _llm(messages: list) -> str:
            return await llm_call_async(url=endpoint_url, model=model, messages=messages, headers=headers,
                                        temperature=0, max_tokens=900, timeout=30,
                                        call_class="utility-extraction", user=(owner or "default"))

        async def _write(mid: str, items: list) -> dict:
            return await _oe.record_texture(mid, items, user=owner)

        n = await capture_texture(narration, message_id, present, elsewhere, room_id, _llm, _write, player_message=player_message)
        if n:  # success-gated: a belt fire is an APPLIED record (the engine accepted at least one item), never an attempt
            from src import orwell_sync_ledger as _sl
            _sl.note_belt(owner, "record-texture")
        return n
    except Exception as e:  # failsoft-ok: record-texture-hook (the capture records its own failures; this guards the import, the reads and the call itself)
        logger.debug(f"[record-texture] hook skipped: {e}")
        try:
            from src import log_rings
            log_rings.record_soft_failure("record-texture:hook-failed", e, corrected="the show goes on without it", user=owner)
        except Exception:  # failsoft-ok: recorder-self
            pass
        return 0

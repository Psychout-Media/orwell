"""ORW-1317 (TC-5.8) - ONE recorder model call per shown reply writes the open texture.

After a reply has been SHOWN, the room-canon capture, the open-ledger capture, what houseguests showed or told about their own lives (this module) and the scene record each still build their OWN request and apply
their OWN fences, validators and engine writes. ``OneCall`` only joins those requests into one model call at temperature 0 with one JSON object, a key per section; each caller parses its
section out of the whole reply with the parser it already had. A section the model leaves out records nothing, except the scene, whose belt then asks on its own (the 0055 consequence
guarantee). Switch: ``settings.record_texture_enabled`` (ON by default).

The own-life section (habits, and ORW-1312 life statements the engine checks against the public card) goes to the engine's ``recordTexture`` door (``{messageId, items}``, once per message id), which decides who was there to hear it. Best-effort and fail-soft; it invents
nothing; the belt is counted (``record-texture``) only when the engine ACCEPTED at least one item.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Awaitable, Callable, Optional

logger = logging.getLogger(__name__)

LlmFn = Callable[[list], Awaitable[str]]
WriteFn = Callable[[str, list], Awaitable[dict]]

SECTIONS = ("ledger", "room", "ownLife", "scene")
RECORDER_MAX_TOKENS = 3200  # the four sections' own caps, added up (700 + 600 + 400 + 1500)
OWN_LIFE_CATEGORIES = ("habit", "catchphrase", "nickname", "running-joke", "wardrobe-style", "food-preference", "biography")
OWN_LIFE_MAX_PER_TURN = 2
BIOGRAPHY_MAX_PER_TURN = 3  # ORW-1312: life statements are counted on their own
OWN_LIFE_MAX_CHARS = 120

_OWN_LIFE_SYSTEM = (
    "You record what a Big Brother houseguest showed or told about THEMSELVES in this narration, so a later scene stays consistent. "
    "Reply IMMEDIATELY with ONLY a JSON object, no prose, no code fence: "
    '{"ownLife":[{"npcId":"<an id from PRESENT>","category":"biography|habit|catchphrase|nickname|running-joke|wardrobe-style|food-preference","text":"<at most 20 words, in the narration\'s own words>"}]} . '
    "biography: EVERY statement a houseguest made aloud about their own life (where they grew up, work, home, family, something that happened to them), keeping their first-person words. "
    "The others: only something plainly lasting about that one houseguest. NEVER a feeling about anyone, a relationship in the house, a plan, a vote, a deal, a secret or a game number. "
    "If a biography line contradicts one under ALREADY SAID for the same houseguest, add \"contradicts\":\"<its id>\" to it. "
    "Most turns have none: reply {\"ownLife\":[]} when unsure."
)


class OneCall:
    """The turn's one recorder call. ``parts`` are the sections that will ask later through :meth:`llm`; ``fixed`` are ``{name: messages}`` known up front. The model is called once,
    when every part has asked or said it is :meth:`done`; with no section at all it is not called."""

    def __init__(self, parts, fixed: dict, url, model, headers, user, fence: str = "") -> None:
        self._waiting = set(parts)
        self._sections = dict(fixed)
        self._url, self._model, self._headers, self._user, self._fence = url, model, headers, user, fence
        self._future: "asyncio.Future" = asyncio.get_running_loop().create_future()
        self._future.add_done_callback(lambda f: f.cancelled() or f.exception())  # a failure nobody awaits is already recorded by the parts that asked
        self._task: "Optional[asyncio.Task]" = None
        self._maybe_send()

    def llm(self, name: str) -> LlmFn:
        async def _ask(messages: list) -> str:
            self._sections[name] = messages
            self._waiting.discard(name)
            self._maybe_send()
            return await asyncio.shield(self._future)
        return _ask

    def done(self, name: str) -> None:
        """The part finished (whether or not it asked)."""
        self._waiting.discard(name)
        self._maybe_send()

    async def reply(self) -> Optional[str]:
        """The whole reply, or None when there is none (nothing asked, or the call failed)."""
        try:
            return await asyncio.shield(self._future)
        except Exception:  # failsoft-ok: reraised-to-the-parts (each asking part records it; the scene belt then makes its own call)
            return None

    def cancel(self) -> None:
        if self._task is not None:
            self._task.cancel()
        self._future.cancel()

    def _maybe_send(self) -> None:
        if self._waiting or self._task is not None or self._future.done():
            return
        if not self._sections:
            self._future.set_result("")
            return
        self._task = asyncio.ensure_future(self._send())

    def messages(self) -> list:
        names = [n for n in SECTIONS if n in self._sections]
        shape = ",".join(f'"{n}":<the JSON object SECTION "{n}" describes>' for n in names)
        system = [self._fence + f"You make {len(names)} independent records of ONE Big Brother turn. Reply IMMEDIATELY with ONLY ONE JSON object, no prose, no code fence: {{{shape}}} . "
                  "Decide each section on its own, from its own instructions and its own input; an empty answer is still that section's object."]
        user = []
        for n in names:
            msgs = self._sections[n]
            instructions = msgs[0]["content"]
            if self._fence and instructions.startswith(self._fence):
                instructions = instructions[len(self._fence):]
            system.append(f'=== SECTION "{n}" ===\n{instructions}')
            user.append(f'=== INPUT FOR "{n}" ===\n' + re.sub(r"\n*JSON:\s*$", "", msgs[-1]["content"]))
        return [{"role": "system", "content": "\n\n".join(system)}, {"role": "user", "content": "\n\n".join(user) + "\n\nJSON:"}]

    async def _send(self) -> None:
        try:
            from src.llm_core import llm_call_async
            out = await llm_call_async(url=self._url, model=self._model, messages=self.messages(), headers=self._headers,
                                       temperature=0, max_tokens=RECORDER_MAX_TOKENS, timeout=60,
                                       call_class="utility-extraction", user=self._user)
        except Exception as e:
            from src import log_rings
            log_rings.record_soft_failure("record-texture:call-failed", e, corrected="the scene belt asks on its own; the side records skip this turn", user=self._user)
            if not self._future.done():
                self._future.set_exception(e)
            return
        if not self._future.done():
            self._future.set_result(out or "")


def clean_own_life(reply: str, present_ids: set, narration: str, said_ids: frozenset = frozenset()) -> list:
    """The ``ownLife`` entries of a reply: a houseguest who is present, a known category, one short line whose words are the narration's own."""
    from src import orwell_open_ledger as _ol
    raw: object = None
    dec = json.JSONDecoder()
    for m in re.finditer(r'\{\s*"ownLife"\s*:\s*\[', reply or ""):
        try:
            raw = dec.raw_decode(reply, m.start())[0].get("ownLife")
        except ValueError:
            continue  # failsoft-ok: tolerant parse of model output; the next candidate is tried
    out: list = []
    habits = lives = 0
    for e in raw if isinstance(raw, list) else []:
        if not isinstance(e, dict):
            continue
        npc, cat, text = e.get("npcId"), e.get("category"), e.get("text")
        if not (isinstance(npc, str) and npc in present_ids and cat in OWN_LIFE_CATEGORIES and isinstance(text, str)):
            continue
        text = " ".join(text.split())
        if not text or len(text) > OWN_LIFE_MAX_CHARS or _ol.grounding(text, narration) < _ol.GROUNDING_MIN:
            continue
        if cat == "biography":
            if lives >= BIOGRAPHY_MAX_PER_TURN:
                continue
            lives += 1
        elif habits >= OWN_LIFE_MAX_PER_TURN:
            continue
        else:
            habits += 1
        item = {"npcId": npc, "category": cat, "text": text}
        clash = e.get("contradicts")
        if cat == "biography" and isinstance(clash, str) and clash in said_ids:
            item["contradicts"] = clash
        out.append(item)
    return out


async def capture_own_life(narration: str, message_id: str, present: list, llm: LlmFn, write: WriteFn, said: Optional[list] = None) -> int:
    """Ask, clean and hand over one shown reply's houseguest habits. Returns how many items the engine ACCEPTED. Never raises."""
    try:
        from src import orwell_open_ledger as _ol
        people = [p for p in present if isinstance(p, dict) and isinstance(p.get("id"), str) and p["id"]]
        if not message_id or not people or len(narration or "") < _ol._MIN_NARRATION_CHARS:
            return 0
        body = narration[:_ol.NARRATION_MAX_CHARS]
        roster = "\n".join(f"- {p['id']}: {str(p.get('name') or 'someone')[:60]}" for p in people)
        lines = [s for s in (said or []) if isinstance(s, dict) and all(isinstance(s.get(k), str) for k in ("id", "npcId", "text"))]
        earlier = "".join(f"\n- {s['id']} ({s['npcId']}): {s['text']}" for s in lines)
        reply = await llm([
            {"role": "system", "content": _OWN_LIFE_SYSTEM},
            {"role": "user", "content": f"PRESENT:\n{roster}\n\n" + (f"ALREADY SAID:{earlier}\n\n" if earlier else "") + f"THE NARRATION:\n{body}\n\nJSON:"},
        ])
        items = [{"type": "ownLife", "entry": e} for e in clean_own_life(reply or "", {p["id"] for p in people}, body, frozenset(s["id"] for s in lines))]
        if not items:
            return 0
        res = await write(message_id, items)
        rows = res.get("results") if isinstance(res, dict) else None
        for r in rows if isinstance(rows, list) else []:  # ORW-1312: a statement against the card or their own story (codes only, never the words)
            if isinstance(r, dict) and str(r.get("reason") or "").startswith("contradicts-"):
                logger.info(f"[record-texture] own-life statement refused: {r['reason']}")
        return sum(1 for r in rows if isinstance(r, dict) and r.get("accepted") is True) if isinstance(rows, list) else 0
    except Exception as e:  # failsoft-ok: texture-capture (fail-soft: texture is enrichment, never the turn; the failure is recorded)
        logger.debug(f"[record-texture] skipped: {e}")
        try:
            from src import log_rings
            log_rings.record_soft_failure("record-texture:capture-failed", e, corrected="the show goes on without it")
        except Exception:  # failsoft-ok: recorder-self
            pass
        return 0


async def after_turn(narration: str, owner, llm: LlmFn) -> int:
    """The live hook (called from the agent loop's end-of-turn banking) with this turn's shared call. A no-op when the engine named no message id for this turn."""
    try:
        from src import orwell_engine as _oe
        message_id = _oe.noted_message_id(owner)
        if not message_id:
            return 0
        wa = await _oe.whereabouts(user=owner)
        present = (wa.get("present") if isinstance(wa, dict) else None) or []

        async def _write(mid: str, items: list) -> dict:
            res = await _oe.record_texture(mid, items, user=owner)
            rows = res.get("results") if isinstance(res, dict) else None
            if isinstance(rows, list):  # ORW-1274: what this turn recorded, for the new-facts share (the items the engine accepted, in order)
                from src import orwell_turn_records
                for it, r in zip(items, rows):
                    if isinstance(r, dict) and r.get("accepted") is True and isinstance(it, dict) and isinstance(it.get("entry"), dict):
                        orwell_turn_records.note_record(owner, "biography", it["entry"].get("text"))
            return res

        said: list = []
        room = wa.get("room") if isinstance(wa, dict) else None
        if present and isinstance(room, str) and room:
            try:
                view = await _oe.room_canon_of(room, user=owner)
                said = (view.get("said") if isinstance(view, dict) else None) or []
            except Exception as e:  # failsoft-ok: texture-capture (without the earlier lines the engine's card check still applies)
                logger.debug(f"[record-texture] earlier statements unread: {e}")

        n = await capture_own_life(narration, message_id, present, llm, _write, said)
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

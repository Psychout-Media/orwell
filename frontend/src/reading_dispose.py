"""ORW-1290 (TC-3.2, slice 1): the engine disposes of what the reading call proposed, before the narrator.

Under ``ORWELL_WORLD_FIRST`` AND ``ORWELL_READING_CALL`` only. Once per player message the reading (`reading_turn.read_before_narrator`) gives proposals; the plain, single-target ones are committed here through the doors the engine
already has, by the ONE commit routine act-first uses (`orwell_player_move.commit_acts`): a move to ONE named room (moveTo), a search for ONE named houseguest (the engine walks it leg by leg), a bed (turnIn, which the agent loop
dispatches from the stash). The engine decides legality and cost; a refusal comes back as a note the narrator voices. No pattern decides anything here: the model's reading is the only reading.

One path only: when the reading owns the message this returns True and the caller's old move slots (escort, follow, private talk, act-first, the engine's text parser) do not run for it. When the reading failed, found nothing the engine
can commit, or holds an act this slice does not dispose (people asked to different places), it returns False and the old paths run exactly as they did. The gates stay until ORW-1300.
ORW-1300 slices: an invitation along (one or several, and a private one: ORW-1520) and a walk after a houseguest with no place said (ORW-1520) are committed here; a call-over and a wait are kept in `reading_intents` for their own doors (the summon rule, the hang-out), whose word gates stand down for that message.
ORW-1541: a confrontation, an accused pre-show tie, drawing someone out, and outing or trading a secret go to the engine through `reading_accusations`; proposing an alliance goes through the pitch door.
Never raises.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

logger = logging.getLogger("orwell.reading_dispose")

#: Kinds that carry no engine act: talk, ask, pitch, promise... never block ownership of a message that also holds a plain act, never commit anything here.
_NO_ACT = frozenset({"talk", "ask", "pitch", "promise", "confront", "accuse-tie", "confide", "expose", "trade", "leave", "ask-juror", "ask-privacy", "listen-in", "interrupt", "source-ask", "source-answer", "meeting-call", "advance", "other"})


#: ORW-1294: owners whose CURRENT message had a promise the reading proposed and the engine disposed (recorded or refused). While set, the promise belts and the plan-commit pledge stand down for that message,
#: so one promise is never decided twice. Cleared at the start of each message's reading.
_PROMISE_TOOK: dict = {}
_READ_OK: dict = {}  # ORW-1069 slice 3: user -> the message key the reading read this turn (any outcome of a usable read, a promise or none): the reading's meaning decides the player's own promise
#: ORW-781: the claim the reading found the player TELLING in the current message ({msg key, statement}); the scene record (the model's own, or the belt's) carries it to the engine, which decides whether it was true. Replaced each message.
_STATEMENT_READ: dict = {}


def note_statement(user: Optional[str], text: Any, proposals: Any) -> None:
    """Keep the first statement the reading proposed for this message (none: clear last message's)."""
    _STATEMENT_READ.pop(user or "default", None)
    for p in (proposals if isinstance(proposals, list) else []):
        if isinstance(p, dict) and isinstance(p.get("statement"), dict):
            _STATEMENT_READ[user or "default"] = {"msg": _msg_key(text), "statement": dict(p["statement"]), "text": str(text or "")[:2000]}
            return


def statement_read(user: Optional[str], withIds: Any = None) -> Optional[dict]:
    """The reading's statement for the owner's current message, only when its listener is in the scene being recorded (`withIds`); None otherwise."""
    got = _STATEMENT_READ.get(user or "default")
    if not got:
        return None
    st = got["statement"]
    if isinstance(withIds, list) and st.get("to") not in withIds:
        return None
    from src.agent_loop import _player_move_is_only_questions  # ORW-781: a move that only asks tells nobody anything
    if _player_move_is_only_questions(got.get("text")):
        return None
    return dict(st)


def _msg_key(text: Any) -> str:
    return " ".join(str(text or "").split())[:400]


def read_decided(user: Optional[str], text: Any = None) -> bool:
    """True when the turn reading was read for THIS message (a usable read, whether or not it proposed a promise): the reading's own typed meaning (what, voiced, conditional, sure) already decided whether the player promised, so no word list second-guesses it.
    False when the reading is off, failed or timed out, so every belt behaves as before."""
    got = _READ_OK.get(user or "default")
    return got is not None and (text is None or got == _msg_key(text))


def promise_took(user: Optional[str], text: Any = None) -> bool:
    """True when the reading's promise for THIS message was disposed. With `text` given, the mark counts only for that very message (a later message never inherits it); without, only the owner's current mark."""
    got = _PROMISE_TOOK.get(user or "default")
    return got is not None and (text is None or got == _msg_key(text))


async def dispose_promises(proposals: Any, *, user: Optional[str], text: str, roster: dict, client_msg_id: Optional[str] = None, engine: Any = None) -> int:
    """ORW-1294 (TC-3.6): each typed promise the reading proposed goes to the engine's `disposePromise` at once (witnesses = the engine's earshot; a conditional is refused there). Returns how many the engine
    RECORDED. A proposal with no typed `what`, or no one named, is left to the old paths (nothing is marked). Never raises."""
    n = 0
    try:
        if engine is None:
            from src import orwell_engine as engine  # type: ignore[no-redef]
        from src.ooc_aside import is_aside_only
        if is_aside_only(text):  # ORW-1532: an out-of-character aside was said to nobody in the house
            return 0
        key = user or "default"
        for i, p in enumerate(proposals if isinstance(proposals, list) else []):
            if not isinstance(p, dict) or p.get("kind") != "promise" or not isinstance(p.get("promise"), dict):
                continue
            ids = [x for x in ((p.get("targets") or {}).get("ids") or []) if x in roster]
            pr = p["promise"]
            if not ids and pr["what"] == "evict-vote" and pr.get("subject") in roster:
                ids = [pr["subject"]]  # ORW-1532: said to nobody by name: the engine takes who heard it
            if not ids:
                continue
            res = await engine.dispose_promise(pr["what"], ids, subject=pr.get("subject"), text=str(p.get("words") or text)[:400], conditional=bool(pr.get("conditional")), user=user,
                                               idempotency_key=(f"promise:{client_msg_id}:{i}" if client_msg_id else None))
            if not isinstance(res, dict):
                continue
            _PROMISE_TOOK[key] = _msg_key(text)  # the engine answered: its verdict (recorded or refused) stands for this message
            if res.get("outcome") == "recorded":
                n += 1
        if n:
            try:
                from src import orwell_sync_ledger as _led
                _led.note_counter(user, "reading-promise-recorded", n)
                _led.note_counter(user, "reading-commit:promise", n)  # ORW-1300: which kind the reading committed (the ledger row carries the turn id)
            except Exception:  # failsoft-ok: telemetry only
                pass
    except Exception as exc:  # failsoft-ok: the old promise paths run (nothing was marked unless the engine answered)
        try:
            from src import log_rings
            log_rings.record_soft_failure("reading-dispose:promise-failed", exc, corrected="the ordinary promise belts run", user=user)
        except Exception:  # failsoft-ok: the recorder itself is down
            logger.warning("[reading-dispose] promise failed (fail-soft): %s", type(exc).__name__)
    return n


#: ORW-1293: owners whose CURRENT message had a whereabouts question the engine answered (the old phrase-read house search stands down for it).
_ASK_TOOK: dict = {}


def whereabouts_answered(user: Optional[str], text: Any) -> bool:
    """True when the engine answered a whereabouts question of THIS message: its answer is in the world block, and no second one is built from the words."""
    got = _ASK_TOOK.get(user or "default")
    return got is not None and got == _msg_key(text)


def source_from(proposals: Any, *, roster: dict) -> dict:
    """ORW-1678 (0151): what the turn's reading made of the player's words about a source, as the engine's structured ask: `ask` (who they put it to, roster ids), `answer` (who they name as the source, roster ids,
    and whether they declined), or `none` (the reading ran and found neither). Typed ids and a typed flag from the reading; no word is read here."""
    for p in proposals if isinstance(proposals, list) else []:
        if not isinstance(p, dict) or p.get("kind") not in ("source-ask", "source-answer"):
            continue
        t = p.get("targets") if isinstance(p.get("targets"), dict) else {}
        ids = list(dict.fromkeys(i for i in (t.get("ids") or []) if isinstance(i, str) and i in roster))
        if p["kind"] == "source-ask":
            return {"kind": "ask", "who": ids}
        return {"kind": "answer", "named": ids, **({"declined": True} if p.get("declined") is True else {})}
    return {"kind": "none"}


def meeting_from(proposals: Any) -> Optional[dict]:
    """ORW-1300: the house meeting the reading says the player calls: the first meeting-call's typed `meeting` ({} with no claim), or None."""
    for p in proposals if isinstance(proposals, list) else []:
        if isinstance(p, dict) and p.get("kind") == "meeting-call":
            return dict(p.get("meeting") or {})
    return None


def split_asks(proposals: Any) -> tuple:
    """The questions asked before the player's first act of another sort, and those asked after it, as (index, proposal): a question is answered where the player was when they put it."""
    before: list = []
    after: list = []
    acted = False
    for i, p in enumerate(proposals if isinstance(proposals, list) else []):
        if not isinstance(p, dict):
            continue
        if p.get("kind") == "ask" and isinstance(p.get("about"), dict):
            (after if acted else before).append((i, p))
        elif p.get("kind") not in _NO_ACT:
            acted = True
    return before, after


async def dispose_asks(asks: list, *, user: Optional[str], text: str, roster: dict, client_msg_id: Optional[str] = None, engine: Any = None) -> int:
    """ORW-1293 (TC-3.5): each typed question that matters to the game, put to ONE houseguest, goes to the engine's `disposeAsk` before the settle; the engine's answer rides the world block. Returns how many the
    engine answered. Never raises."""
    n = 0
    try:
        from src.ooc_aside import is_aside_only
        if not asks or is_aside_only(text):
            return 0
        for i, p in asks:
            about = p["about"]
            subject = about.get("subject")
            ids = [x for x in ((p.get("targets") or {}).get("ids") or []) if x in roster and x != subject and x != "player"]
            if len(ids) != 1:
                continue  # nobody, or several, asked by name: no one answer to decide
            res = await engine.dispose_ask(ids[0], about["topic"], subject, user=user, idempotency_key=(f"ask:{client_msg_id}:{i}" if client_msg_id else None))
            if isinstance(res, dict) and res.get("outcome") == "answered":
                n += 1
                if about["topic"] == "whereabouts":
                    _ASK_TOOK[user or "default"] = _msg_key(text)
        if n:
            try:
                from src import orwell_sync_ledger as _led
                _led.note_counter(user, "reading-ask-answered", n)
                _led.note_counter(user, "reading-commit:ask-answered", n)  # ORW-1300: which kind the reading committed (the ledger row carries the turn id)
            except Exception:  # failsoft-ok: telemetry only
                pass
    except Exception as exc:  # failsoft-ok: the turn goes on without an engine answer (the block carries none)
        try:
            from src import log_rings
            log_rings.record_soft_failure("reading-dispose:ask-failed", exc, corrected="the narrator answers without an engine outcome", user=user)
        except Exception:  # failsoft-ok: the recorder itself is down
            logger.warning("[reading-dispose] ask failed (fail-soft): %s", type(exc).__name__)
    return n


async def dispose_stay(proposals: Any, *, user: Optional[str], text: Any, client_msg_id: Optional[str] = None, engine: Any = None) -> bool:
    """ORW-1603: the reading says the player asked their private-talk partner to STAY (a typed flag, never words matched here). The engine weighs it into the partner's answer to being asked away by one who broke in,
    only while such an ask stands; the answer rides the game state (`takeAway`) to the narrator. Needs no move and never blocks one. True when the engine answered; never raises."""
    try:
        if not any(isinstance(p, dict) and p.get("asksToStay") is True for p in (proposals if isinstance(proposals, list) else [])):
            return False
        from src.ooc_aside import is_aside_only
        if is_aside_only(text):
            return False
        ids = list(dict.fromkeys(i for p in (proposals if isinstance(proposals, list) else []) if isinstance(p, dict) and p.get("asksToStay") is True for i in ((p.get("targets") or {}).get("ids") or []) if isinstance(i, str)))  # the plea goes to these houseguests: the engine weighs it only when one of them is the partner being taken away
        res = await engine.ask_for_privacy(ids or None, stay=True, idempotency_key=(f"stay:{client_msg_id}" if client_msg_id else None), user=user)
        return isinstance(res, dict) and res.get("outcome") == "asked"
    except Exception as exc:  # failsoft-ok: the partner answers on their own reads, as if the player had not said it
        try:
            from src import log_rings
            log_rings.record_soft_failure("reading-dispose:stay-failed", exc, corrected="the partner answers without the plea", user=user)
        except Exception:  # failsoft-ok: the recorder itself is down
            logger.warning("[reading-dispose] stay failed (fail-soft): %s", type(exc).__name__)
        return False


async def dispose_privacy(proposals: Any, *, user: Optional[str], text: Any, client_msg_id: Optional[str] = None, engine: Any = None) -> bool:
    """ORW-1523: the player asked whoever walked in for some privacy. The engine asks them (each decides by who they are) and the narrator is told who left and who stayed. True when the engine answered."""
    asks = [p for p in (proposals if isinstance(proposals, list) else []) if isinstance(p, dict) and p.get("kind") == "ask-privacy"]
    if not asks:
        return False
    ids = list(dict.fromkeys(i for p in asks for i in ((p.get("targets") or {}).get("ids") or []) if isinstance(i, str)))
    res = await engine.ask_for_privacy(ids or None, idempotency_key=(f"privacy:{client_msg_id}" if client_msg_id else None), user=user)
    answers = [a for a in (res.get("answers") or []) if isinstance(a, dict)] if isinstance(res, dict) and res.get("outcome") == "asked" else []
    if not answers:
        return False
    notes = [f"The player asked {a.get('name')} for some privacy and the game's answer is: {a.get('name')} " + ("STEPPED OUT. Voice them going, in their own manner." if a.get("left") else "STAYED. Voice them staying on, in their own manner; they can hear what is said.") for a in answers]
    from src import act_first as af
    af.put_stash(user or "default", {"outcome": "reading", "text": text, "done": [("askForPrivacy", {"npcIds": [a.get("id") for a in answers]}, True)], "pending": [], "blocked": [], "notes": notes})
    af.put_commit_memo(user or "default", client_msg_id, notes)
    try:
        from src import orwell_sync_ledger as _led
        _led.note_counter(user, "reading-disposed", 1)
        _led.note_counter(user, "reading-commit:privacy", 1)  # ORW-1300: which kind the reading committed (the ledger row carries the turn id)
    except Exception:  # failsoft-ok: telemetry only
        pass
    return True


#: ORW-1300: speech that may ride along with a walk with someone.
_SPEECH = frozenset({"talk", "ask", "pitch", "promise", "confront", "accuse-tie", "confide", "expose", "trade", "source-ask", "source-answer"})


def _plain_walk(p: dict, dest: str) -> bool:
    t = p.get("targets") if isinstance(p.get("targets"), dict) else {}
    return p.get("kind") == "move" and not t.get("ids") and t.get("room") == dest


#: The acts that change where the player is / who they are with. One message commits at most one of them.
MOVEMENT_ACTS = frozenset({"moveTo", "escort", "search", "follow", "turnIn"})


def company_room(wa: Any) -> Optional[str]:
    """Where a player who is ALONE goes to find someone: the neighbouring room with the most houseguests. None when someone is already with them, or nobody is next door."""
    if not isinstance(wa, dict) or wa.get("present"):
        return None
    near = [(len(n.get("present") or []), n.get("room")) for n in (wa.get("nearby") or []) if isinstance(n, dict) and n.get("room") and n.get("present")]
    return max(near, key=lambda x: x[0])[1] if near else None


def acts_from(proposals: list, *, roster: dict, here: Optional[str], company: Optional[str] = None) -> Optional[list]:
    """The (tool, args) acts this slice commits from a reading's proposals, in the order read; [] when none; None when a proposal holds an act it does not dispose (the old paths then own the whole message)."""
    from src import reading_intents as ri
    acts: list = []
    invites = ri.split_invites(proposals, roster=roster, here=here)["invites"]  # ORW-1300: a call-over that says another place is an invitation along
    if invites:
        dest = invites[0][1]
        if any(room != dest for _h, room in invites):
            return None  # people asked to different places: the old paths
        if any(isinstance(p, dict) and p.get("kind") not in _NO_ACT and p.get("kind") != "call-over" and not _plain_walk(p, dest) for p in proposals):
            return None  # an invitation mixed with another act that changes the game
        return [("escort", {"id": hid, "name": roster[hid], "room": dest}) for hid, _room in invites]  # ORW-1520: each is asked and answers for themselves
    for p in proposals if isinstance(proposals, list) else []:
        if not isinstance(p, dict):
            continue
        kind = p.get("kind")
        t = p.get("targets") if isinstance(p.get("targets"), dict) else {}
        ids = [i for i in (t.get("ids") or []) if isinstance(i, str)]
        ids = list(dict.fromkeys(ids))
        room = t.get("room") if isinstance(t.get("room"), str) else None
        if kind in _NO_ACT:
            continue
        if kind == "move":
            if not room:
                if not ids or ids[0] not in roster or t.get("roomOptions"):
                    return None  # no place and nobody to follow: the old parser
                acts.append(("follow", {"id": ids[0], "name": roster[ids[0]]}))  # ORW-1520: after them, to wherever the engine has them going
                continue
            if ids:
                if any(i not in roster for i in ids) or any(q is not p and not (isinstance(q, dict) and room != here and q.get("kind") in _SPEECH) for q in proposals):
                    return None  # someone not in the house, or a walk mixed with more than speech to another room: the old paths
                return [("escort", {"id": i, "name": roster[i], "room": room}) for i in ids]  # a walk WITH houseguests: the engine asks each (they come or decline) and walks the player
            if room != here:
                acts.append(("moveTo", {"room": room}))
        elif kind == "search":
            if not ids:  # looking for anyone to talk to: alone, they go where people are (the narrator walked them there in words only, and every line there was then cut)
                if company:
                    acts.append(("moveTo", {"room": company}))
                continue
            if len(ids) != 1 or ids[0] not in roster:
                return None
            acts.append(("search", {"who": roster[ids[0]], "id": ids[0]}))
        elif kind == "bed":
            acts.append(("turnIn", {}))
        elif kind == "claim-bed":  # ORW-1651: a bed claimed in a bedroom the reading named; no room, no claim (the old paths)
            if not room:
                return None
            acts.append(("claimBed", {"room": room, "kind": "any"}))
        elif kind in ("swap-bed", "bed-near"):  # ORW-1666: a swap ask or a bed near ONE houseguest on the roster; the engine decides, the owner answers from how they feel
            if len(ids) != 1 or ids[0] not in roster:
                return None
            acts.append(("bedAsk", {"who": ids[0], "ask": "swap" if kind == "swap-bed" else "near", "name": roster[ids[0]]}))
        elif kind == "call-over":
            continue  # ORW-1300: the summon rule's (`summon_call`), after the player's own act
        else:  # anything new: not this slice's
            return None
    if sum(1 for a in acts if a[0] in MOVEMENT_ACTS) > 1:
        return None  # one message commits at most ONE act that changes where the player is or who they are with (never two moves, never a move AND a search or a bed): the old paths own an ambiguous message
    return acts


#: ORW-1649: the acts this module commits itself that act-first's fact checks cover (follow / followInvite / escort have their own engine checks).
_CHECKED = frozenset({"moveTo", "search", "turnIn", "nap", "claimBed"})


def checked_acts(acts: list, *, text: Any, here: Optional[str], names: Any, roster: dict, pending_kind: str = "", company: Optional[str] = None) -> bool:
    """ORW-1649 (Coordinator ruling, option A): True when every move, search and bed the reading would commit passes act-first's FACT checks (`act_first.validate_calls(words=False)`): a real room of the
    house, a houseguest on the roster, sleep always last, nothing a binding card holds. Nothing is checked against the player's words: what they meant is the reading's read (ORW-1347 rooms by meaning
    stand), and its precision is measured on the dev near-miss set. The board was already applied (a turnIn here is a night it allows; a nap a day it allows). A walk to where the company is (a nameless
    search) is the engine's own choice of room. False on any drop: the caller commits nothing and the ordinary paths run. Never raises (an error is a drop)."""
    try:
        from src import act_first as af
        calls: list = []
        want: list = []
        for tool, args in acts:
            if tool not in _CHECKED or (tool == "moveTo" and company and args.get("room") == company):
                continue
            if tool == "moveTo":
                calls.append({"name": "moveTo", "arguments": {"rooms": [args.get("room")]}})
                want.append(("moveTo", args.get("room")))
            elif tool == "search":
                calls.append({"name": "search", "arguments": {"who": args.get("who")}})
                want.append(("search", args.get("who")))
            elif tool == "claimBed":  # ORW-1651: a real bedroom; whether a bed is free is the engine's own answer at the claim door
                calls.append({"name": "claimBed", "arguments": {"room": args.get("room"), "kind": "any"}})
                want.append(("claimBed", args.get("room")))
            else:  # turnIn or nap: the player going to sleep now (the board already allowed it)
                calls.append({"name": "turnIn", "arguments": {}})
                want.append(("turnIn", None))
        if not calls:
            return True
        ctx = {"pending_kind": pending_kind or None, "here": here, "people": list(roster.values()), "room_names": names, "sleep_ok": True}
        got = af.validate_calls(calls, text=af.clean_text(text), rooms=list(_house_rooms()), ctx=ctx, words=False)
        return [(t, a.get("room") if t in ("moveTo", "claimBed") else a.get("who") if t == "search" else None) for t, a in got] == want
    except Exception as exc:  # failsoft-ok: a check that cannot run commits nothing; the ordinary paths run
        logger.warning("[reading-dispose] act checks failed (fail-soft): %s", type(exc).__name__)
        return False


def _house_rooms():
    from src.agent_loop import _HOUSE_ROOMS
    return _HOUSE_ROOMS


def _daytime_nap_allowed(status: Any) -> bool:
    """ORW-1552: a started game in the morning or afternoon with no card open; the engine still has the last word on the nap."""
    if not isinstance(status, dict) or status.get("started") is False or status.get("finished") or status.get("seasonOver"):
        return False
    pend = status.get("pending")
    if isinstance(pend, dict) and (pend.get("kind") or "").strip():
        return False
    return str(status.get("timeOfDay") or "").strip().lower() in ("morning", "afternoon")


def open_place(proposals: Any) -> Optional[list]:
    """ORW-1347: the rooms the player's going (or asking someone along) could mean when the reading could not settle it; None when there is no such act."""
    for p in proposals if isinstance(proposals, list) else []:
        if isinstance(p, dict) and p.get("kind") in ("move", "call-over"):
            opts = (p.get("targets") or {}).get("roomOptions")
            if opts:
                return list(opts)
    return None


async def _ask_which_place(rooms: list, *, proposals: list, roster: dict, wa: Any, text: str, user: Optional[str], client_msg_id: Optional[str], previous_reply: Optional[str], engine: Any) -> bool:
    """ORW-1347: nothing moves and the player is asked in the scene, as a person would. False when a card decision is open (it owns the turn)."""
    status = await engine.game_status(user=user)
    pend = ((status or {}).get("pending") or {}) if isinstance(status, dict) else {}
    if isinstance(pend, dict) and (pend.get("kind") or "").strip():
        return False
    from routes import chat_helpers as _ch
    from src import act_first as af, orwell_player_move as pm
    names = _ch.room_names_of(wa)
    note = (f"The player means to go somewhere (or to take someone there), but their words could mean {' or '.join(_ch.room_ref(r, names) for r in rooms)}: nobody moved and nothing changed. "
            "Do not pick for them; have it asked in the scene, as a person would ask which one they mean.")
    extra = {"previous_reply": previous_reply} if previous_reply else {}
    await engine.resolve_player_move(text, f"move:{client_msg_id}" if client_msg_id else None, user=user, skip=["move", "bed"], **extra)  # the other text resolvers still run; none may guess the room
    pm._DECIDED.add(user or "")
    pitch = pitch_from(proposals, roster=roster)
    if pitch is not None and await _dispose_pitch(pitch, text=text, user=user, client_msg_id=client_msg_id, engine=engine):
        af.add_stash_notes(user or "default", [note])
    else:
        af.put_stash(user or "default", {"outcome": "reading", "text": text, "done": [], "pending": [], "blocked": [], "notes": [note]})
    return True


def private_from(proposals: list, *, roster: dict, here: Optional[str]) -> Optional[str]:
    """ORW-1520: the ONE houseguest the player asks to be alone with, naming no other place; None when there is none, or when the message also does something else that changes the game."""
    asked = [p for p in proposals if isinstance(p, dict) and p.get("private") and p.get("kind") in ("move", "call-over")] if isinstance(proposals, list) else []
    if len(asked) != 1 or any(p is not asked[0] and not (isinstance(p, dict) and p.get("kind") in _NO_ACT) for p in proposals):
        return None
    t = asked[0].get("targets") if isinstance(asked[0].get("targets"), dict) else {}
    ids = [i for i in (t.get("ids") or []) if isinstance(i, str)]
    return ids[0] if len(ids) == 1 and ids[0] in roster and t.get("room") in (None, here) else None


def private_about(proposals: list, *, roster: dict, alone_with: str) -> list:
    """ORW-1604: whom the private word is about, as the reading read it (`privateAbout` on the one private ask): a roster id other than the one asked, or nothing."""
    for p in proposals if isinstance(proposals, list) else []:
        if isinstance(p, dict) and p.get("private") and p.get("kind") in ("move", "call-over") and isinstance(p.get("privateAbout"), str) and p["privateAbout"] in roster and p["privateAbout"] != alone_with:
            return [p["privateAbout"]]
    return []


_PITCH_DISPOSED: set = set()  # users whose CURRENT message's pitch the engine already answered (the post-reply deal extraction stands down for it)


def pitch_disposed(user) -> bool:
    """One-shot: True once after `_dispose_pitch` answered this user's pitch, then False (the next message starts clean)."""
    k = user or "default"
    if k in _PITCH_DISPOSED:
        _PITCH_DISPOSED.discard(k)
        return True
    return False


def pitch_answered_now(user) -> bool:
    """ORW-1735: a look that does NOT consume the one-shot: has the engine already answered this message's pitch (a deal, alliance or favour committed or refused, with its own note for the narrator)?"""
    return (user or "default") in _PITCH_DISPOSED


_OTHER_RECORDED: set = set()  # users whose CURRENT message's unmatched act was recorded here (the scene-record belt stands down: one scene record per message)


_RECORDED_MESSAGE: dict = {}  # user -> the client message id whose act this module recorded (ORW-1295: the plan's scene never writes a second record for it)


def recorded_message(user, client_msg_id: Optional[str]) -> bool:
    """True when the reading already wrote the scene record for exactly this message. A pure read (the belt's one-shot flag below is untouched)."""
    return bool(client_msg_id) and _RECORDED_MESSAGE.get(user or "default") == client_msg_id


def other_recorded(user) -> bool:
    """One-shot: True once after `_record_other` wrote this user's record, then False."""
    k = user or "default"
    if k in _OTHER_RECORDED:
        _OTHER_RECORDED.discard(k)
        return True
    return False


def other_from(proposals: list, *, roster: dict) -> Optional[dict]:
    """ORW-1296: the ONE unmatched act, as {ids, words}; None unless the message holds exactly one "other" proposal with words and at least one roster houseguest named (nothing else the engine disposes)."""
    if not isinstance(proposals, list) or not proposals:
        return None
    others = [p for p in proposals if isinstance(p, dict) and p.get("kind") == "other"]
    if len(others) != 1 or any(isinstance(p, dict) and p.get("kind") not in ("other", "talk") for p in proposals):
        return None
    p = others[0]
    t = p.get("targets") if isinstance(p.get("targets"), dict) else {}
    ids = [i for i in (t.get("ids") or []) if isinstance(i, str) and i in roster][:8]
    words = str(p.get("words") or "").strip()[:300]
    if not (ids and words):
        return None
    return {"ids": ids, "words": words, **({"nature": p["nature"]} if isinstance(p.get("nature"), str) and p.get("nature") else {})}


async def _record_other(rec: dict, *, text: Any, user: Optional[str], client_msg_id: Optional[str], engine: Any, roster: dict) -> bool:
    """Record what the player did, in their own words, with who was there, so it is never dropped. The engine decides the witnesses and keeps no nature fold without a proposed nature (TC-3.7), so the consequence here is the record itself."""
    # ORW-1295 (TC-3.7): the reading proposes the nature; the engine sizes the fold (bounded, seeded) and records once. A stable key per message makes a retried turn fold once.
    kw: dict = {"kind": rec["nature"]} if rec.get("nature") else {}
    if kw and client_msg_id:
        kw["idempotency_key"] = f"reading-scene:{client_msg_id}"
    r = await engine.record_interaction(rec["words"], with_ids=rec["ids"], initiator="player", user=user, **kw)
    if not isinstance(r, dict) or r.get("error"):
        return False
    from src import act_first as af
    _OTHER_RECORDED.add(user or "default")
    if client_msg_id:
        _RECORDED_MESSAGE[user or "default"] = client_msg_id
    try:
        from src import plan_commit as _pc_ts
        _pc_ts.note_turn_scene(user, client_msg_id, rec["ids"])   # ORW-1288: the reading's record names who this message talks with
    except Exception:  # failsoft-ok: companions-only (an unnamed ask then takes nobody)
        pass
    note = "What the player just did is recorded in the game in their own words: " + rec["words"] + ". Voice it as the player's own act; the game has no rule for it, so add no outcome, prize or rule."
    af.put_stash(user or "default", {"outcome": "reading", "text": text, "done": [("recordInteraction", {"with": rec["ids"]}, True)], "pending": [], "blocked": [], "notes": [note]})
    af.put_commit_memo(user or "default", client_msg_id, [note])
    try:
        from src import orwell_sync_ledger as _led
        _led.note_counter(user, "reading-disposed", 1)
        _led.note_counter(user, "reading-commit:record-other", 1)  # ORW-1300: which kind the reading committed (the ledger row carries the turn id)
    except Exception:  # failsoft-ok: telemetry only
        pass
    return True


def answer_from(proposals: Any, *, roster: dict) -> Optional[dict]:
    """ORW-1248: the player's answer to a deal a houseguest put to them, as {vote: accept|decline}; None unless exactly one proposal carries a closed `offerAnswer` (two different answers in one message are no answer)."""
    votes = [p["offerAnswer"] for p in (proposals if isinstance(proposals, list) else []) if isinstance(p, dict) and p.get("offerAnswer") in ("accept", "decline")]
    return {"vote": votes[0]} if len(votes) == 1 else None  # exactly one answer: two of them, even alike, are not one clear answer


async def _dispose_offer_answer(ans: dict, offer: dict, *, text: Any, user: Optional[str], client_msg_id: Optional[str], engine: Any, merge: bool = False) -> bool:
    """ORW-1248: the player answered the houseguest's standing offer. `merge`: the same message also walked the player, so the answer joins that move's stash instead of replacing it. The ENGINE adjudicates (it may refuse an accept on the houseguest's own state) and the narrator is told the outcome as fact. True once the engine answered."""
    r = await engine.submit_decision({"kind": "deal-offer", "vote": ans["vote"]}, **({"idempotency_key": f"offer-answer:{client_msg_id}"} if client_msg_id else {}), user=user)
    if not isinstance(r, dict) or r.get("error"):
        return False
    who = str(((offer.get("from") or {}) if isinstance(offer.get("from"), dict) else {}).get("name") or "the houseguest")
    refused = r.get("refused") is True
    accepted = ans["vote"] == "accept" and not refused and r.get("offerMade") is not False  # the engine says when an accept bound nobody (the term is no longer keepable, or they left)
    if ans["vote"] == "accept" and not accepted:
        refused, r = True, {**r, "reason": r.get("reason") or "the deal could not be made now"}
    from src import act_first as af
    _PITCH_DISPOSED.add(user or "default")
    note = (f"The player answered the deal {who} put to them and the game took their answer: ACCEPTED. Voice the player as agreeing; do not add or change terms, and do not say the deal is on the books (the board shows whether it stands)." if accepted else
            f"The player answered the deal {who} put to them and the game's answer is: DECLINED. No deal exists"
            f"{(' (the stated reason is ' + str(r.get('reason')) + ')') if refused and r.get('reason') else ''}. Voice that, in the houseguests' own words; never have it accepted.")
    done_acts = [("submitDecision", {"kind": "deal-offer", "vote": ans["vote"]}, True)] if accepted else []
    if merge:
        af.put_commit_memo(user or "default", client_msg_id, af.add_stash_notes(user or "default", [note], done_acts))
    else:
        af.put_stash(user or "default", {"outcome": "reading", "text": text, "done": done_acts, "pending": [],
                                         "blocked": [] if accepted else [("submitDecision", {"kind": "deal-offer"})], "notes": [note]})
        af.put_commit_memo(user or "default", client_msg_id, [note])
    try:
        from src import orwell_sync_ledger as _led
        _led.note_counter(user, "reading-disposed", 1)
        _led.note_counter(user, "reading-commit:offer-answer", 1)  # ORW-1300: which kind the reading committed (the ledger row carries the turn id)
    except Exception:  # failsoft-ok: telemetry only
        pass
    return True


def pitch_other(proposals: Any, *, roster: dict) -> Optional[dict]:
    """ORW-1248: a pitch the engine has no deal rule for (no closed kind, two partners, more than one pitch) is still the player's act: {ids, words}, to be recorded in their own words and never dropped. None unless
    the message holds pitches that name at least one roster houseguest and carry words."""
    ps = [p for p in (proposals if isinstance(proposals, list) else []) if isinstance(p, dict) and p.get("kind") == "pitch"]
    ids = list(dict.fromkeys(i for p in ps for i in ((p.get("targets") or {}).get("ids") or []) if isinstance(i, str) and i in roster))[:8]
    words = " ".join(str(p.get("words") or "").strip() for p in ps).strip()[:300]
    return {"ids": ids, "words": words} if ps and ids and words else None


def pitch_from(proposals: list, *, roster: dict) -> Optional[dict]:
    """ORW-1291: the ONE deal the reading found, as {id, name, kind, terms}; None unless exactly one pitch names a known deal kind and exactly one roster houseguest (a vote deal naming two, an unclear kind, or two pitches stay with the old paths).
    ORW-1541: a proposed alliance may name several, and is {social: "form-alliance", ids, names, allianceName}."""
    pitches = [p for p in proposals if isinstance(p, dict) and p.get("kind") == "pitch"] if isinstance(proposals, list) else []
    if len(pitches) != 1:
        return None
    p = pitches[0]
    t = p.get("targets") if isinstance(p.get("targets"), dict) else {}
    ids = [i for i in (t.get("ids") or []) if isinstance(i, str)]
    from src.reading_call import DEAL_KINDS, SOCIAL_KINDS
    terms = str(p.get("words") or "")[:200] or "the player's proposal"
    if p.get("socialKind") == "form-alliance" and p.get("dealKind") not in DEAL_KINDS:
        ids = list(dict.fromkeys(ids))
        if not ids or len(ids) > 7 or any(i not in roster for i in ids):
            return None
        return {"social": "form-alliance", "ids": ids, "names": [roster[i] for i in ids], "allianceName": str(p.get("allianceName") or ""), "terms": terms}
    if len(ids) != 1 or ids[0] not in roster:
        return None
    if p.get("socialKind") in SOCIAL_KINDS and p.get("dealKind") not in DEAL_KINDS:
        return {"id": ids[0], "name": roster[ids[0]], "social": p["socialKind"], "terms": terms}  # ORW-1292
    if p.get("dealKind") not in DEAL_KINDS:
        return None
    return {"id": ids[0], "name": roster[ids[0]], "kind": p["dealKind"], "terms": terms, **({"weeks": p["weeks"]} if p.get("weeks") else {})}


async def _dispose_pitch(pitch: dict, *, text: Any, user: Optional[str], client_msg_id: Optional[str], engine: Any, present_before: Any = None) -> bool:
    """Ask the engine the pitch BEFORE the narrator: it decides accept or refuse from the houseguest's own state (the player cannot talk them into what they would refuse) and records an accepted deal with its witnesses.
    The narrator is told the answer as fact to voice. True when the engine answered (the narrator's own makeDeal and the post-reply extraction then stand down for this message); False when it did not."""
    if pitch.get("social") == "form-alliance":
        return await _dispose_alliance(pitch, text=text, user=user, client_msg_id=client_msg_id, engine=engine)
    wa = {"present": present_before} if present_before is not None else await engine.whereabouts(user=user)
    present = (wa or {}).get("present") if isinstance(wa, dict) else None
    if isinstance(present, list) and pitch["id"] not in {p.get("id") for p in present if isinstance(p, dict) and not p.get("outOfEarshot")}:
        return _nobody_to_hear(pitch, text=text, user=user, client_msg_id=client_msg_id)
    if pitch.get("social"):
        return await _dispose_social(pitch, text=text, user=user, client_msg_id=client_msg_id, engine=engine)
    r = await engine.make_deal(pitch["id"], pitch["kind"], pitch["terms"], user=user, **({"term": {"weeks": pitch["weeks"]}} if pitch.get("weeks") else {}))
    if not isinstance(r, dict) or r.get("error"):
        return False
    from src import act_first as af
    _PITCH_DISPOSED.add(user or "default")
    refused = r.get("refused") is True
    note = (f"The player proposed a {pitch['kind']} deal to {pitch['name']} and the game's answer is: DECLINED. {pitch['name']} does not agree and no deal exists. Voice the refusal in their own words"
            f"{(' (the stated reason is ' + str(r.get('reason')) + ')') if r.get('reason') else ''}; they may hedge or counter, but never accept.") if refused else (
            f"The player proposed a {pitch['kind']} deal to {pitch['name']} and the game's answer is: ACCEPTED. The deal is recorded. Voice them agreeing; do not add or change terms.")
    af.put_stash(user or "default", {"outcome": "reading", "text": text, "done": [] if refused else [("makeDeal", {"with": pitch["id"], "kind": pitch["kind"]}, True)],
                                     "pending": [], "blocked": [("makeDeal", {"with": pitch["id"], "kind": pitch["kind"]})] if refused else [], "notes": [note]})
    af.put_commit_memo(user or "default", client_msg_id, [note])
    try:
        from src import orwell_sync_ledger as _led
        _led.note_counter(user, "reading-disposed", 1)
        _led.note_counter(user, "reading-commit:deal-pitch", 1)  # ORW-1300: which kind the reading committed (the ledger row carries the turn id)
    except Exception:  # failsoft-ok: telemetry only
        pass
    return True


def _nobody_to_hear(pitch: dict, *, text: Any, user: Optional[str], client_msg_id: Optional[str]) -> bool:
    """ORW-1583: the one the player is asking has gone. Nothing is struck with someone who did not hear it, and no later path strikes it from the same words either."""
    from src import act_first as af
    _PITCH_DISPOSED.add(user or "default")
    note = (f"{pitch['name']} is not here and did not hear what the player just said: nothing was agreed and no deal exists. Say plainly that {pitch['name']} is no longer there to answer; "
            "never have anyone answer for them.")
    af.put_stash(user or "default", {"outcome": "reading", "text": text, "done": [], "pending": [], "blocked": [("makeDeal", {"with": pitch["id"]})], "notes": [note]})
    af.put_commit_memo(user or "default", client_msg_id, [note])
    return True


def _remember_alliance(user: Optional[str], res: dict) -> None:
    """ORW-1541: the player's alliance act of this message has the engine's answer: the narrator's own join / form and the alliance back-fill get it instead of making a second one."""
    from src import reading_accusations as ra
    ra.remember(user, [("formAlliance", []), ("joinAlliance", [])], res)


async def _dispose_alliance(pitch: dict, *, text: Any, user: Optional[str], client_msg_id: Optional[str], engine: Any) -> bool:
    """ORW-1541: the player proposed an alliance. Everyone named must be there to hear it; the engine's bond gate decides who is in. False when nothing was put to the engine."""
    wa = await engine.whereabouts(user=user)
    here = {p.get("id") for p in ((wa or {}).get("present") or []) if isinstance(p, dict) and not p.get("outOfEarshot")}
    if not set(pitch["ids"]) <= here:
        return False
    asked = " and ".join(pitch["names"])
    status = await engine.game_status(user=user)
    already = next((a for a in ((status or {}).get("alliances") or []) if set(pitch["ids"]) <= {m.get("id") for m in a.get("members") or []}), None)
    act = ("formAlliance", {"members": pitch["ids"]})
    done: list = []
    blocked: list = []
    if already is not None:
        res = already
        note = f"The player proposed an alliance to {asked}, but they are already in one together (\"{already.get('name')}\"): no second one is made. Voice it as renewing what they have."
    else:
        said = pitch["allianceName"] if pitch["allianceName"].lower() in str(text).lower() else ""  # only a name the player really wrote
        r = await engine.form_alliance(said or "our alliance", pitch["ids"], user=user)
        if isinstance(r, dict) and r.get("error"):
            return False
        inside = {m.get("id") for m in (r.get("members") or [])} if isinstance(r, dict) else set()
        joined = [n for i, n in zip(pitch["ids"], pitch["names"]) if i in inside]
        if joined:
            res = r
            out = [n for i, n in zip(pitch["ids"], pitch["names"]) if i not in inside]
            note = (f"The player proposed an alliance to {asked} and the game's answer is: FORMED with {' and '.join(joined)}. Voice them agreeing, each in their own manner; add no members or terms."
                    + (f" {' and '.join(out)} did NOT join: voice that too." if out else ""))
            done = [act + (True,)]
        else:
            res = {"refused": True}
            note = f"The player proposed an alliance to {asked} and the game's answer is: NO ALLIANCE. Voice each holding back in their own manner; never have them agree."
            blocked = [act]
    _remember_alliance(user, res)
    from src import act_first as af
    _PITCH_DISPOSED.add(user or "default")
    af.put_stash(user or "default", {"outcome": "reading", "text": text, "done": done, "pending": [], "blocked": blocked, "notes": [note]})
    af.put_commit_memo(user or "default", client_msg_id, [note])
    try:
        from src import orwell_sync_ledger as _led
        _led.note_counter(user, "reading-disposed", 1)
        _led.note_counter(user, "reading-commit:alliance", 1)  # ORW-1300: which kind the reading committed (the ledger row carries the turn id)
    except Exception:  # failsoft-ok: telemetry only
        pass
    return True


async def _dispose_social(pitch: dict, *, text: Any, user: Optional[str], client_msg_id: Optional[str], engine: Any) -> bool:
    """ORW-1292: say yes to a houseguest's alliance invitation (the engine's own pitch check and bond gate decide) or call in a favour owed (the engine prices it). Exactly one counterparty. The engine's answer is the answer."""
    who = pitch["name"]
    if pitch["social"] == "join-alliance":
        r = await engine.join_alliance("", user=user, inviter=pitch["id"])
        if isinstance(r, dict) and r.get("error"):
            return False
        ok = isinstance(r, dict) and bool(r) and r.get("refused") is not True
        _remember_alliance(user, r if ok else {"refused": True})
        note = (f"The player said yes to {who}'s invitation and the game's answer is: JOINED. The alliance is recorded. Voice it; add no members or terms." if ok else
                f"The player tried to join an alliance with {who} and the game's answer is: NOT ADMITTED. No alliance exists for them. Voice that in the fiction; never have them admitted.")
    else:
        r = await engine.call_in_favor(pitch["id"], user=user)
        if not isinstance(r, dict) or r.get("error") or not r:
            return False  # no favour owed (or nothing came back): the old paths
        ok = r.get("honored") is True
        note = (f"The player called in a favour with {who} and the game's answer is: HONORED. Voice them doing it." if ok else
                f"The player called in a favour with {who} and the game's answer is: NOT HONORED. Voice the refusal in their own words; they may explain, never agree.")
    from src import act_first as af
    _PITCH_DISPOSED.add(user or "default")
    act = (pitch["social"], {"with": pitch["id"]})
    af.put_stash(user or "default", {"outcome": "reading", "text": text, "done": [act + (True,)] if ok else [], "pending": [], "blocked": [] if ok else [act], "notes": [note]})
    af.put_commit_memo(user or "default", client_msg_id, [note])
    try:
        from src import orwell_sync_ledger as _led
        _led.note_counter(user, "reading-disposed", 1)
        _led.note_counter(user, "reading-commit:social", 1)  # ORW-1300: which kind the reading committed (the ledger row carries the turn id)
    except Exception:  # failsoft-ok: telemetry only
        pass
    return True


async def dispose_before_narrator(text: Any, user: Optional[str], client_msg_id: Optional[str] = None, *, sess: Any = None, previous_reply: Optional[str] = None,
                                  engine: Any = None, reading: Optional[dict] = None, call: Any = None) -> bool:
    """True when the reading owned this message's act (committed, or refused by the engine); False when the old paths must run."""
    from src import reading_accusations as ra
    ra.clear(user)  # ORW-1541: last message's confrontations and accusations are over
    try:
        return await _dispose(text, user, client_msg_id, sess=sess, previous_reply=previous_reply, engine=engine, reading=reading, call=call)
    finally:
        try:
            ra.flush(user, text, client_msg_id)  # whatever the engine answered is voiced, however the rest of the message went
        except Exception as exc:  # failsoft-ok: the answer stands in the game; only its note is lost
            logger.warning("[reading-dispose] accusation note failed (fail-soft): %s", type(exc).__name__)


async def _dispose(text: Any, user: Optional[str], client_msg_id: Optional[str], *, sess: Any, previous_reply: Optional[str], engine: Any, reading: Optional[dict], call: Any) -> bool:
    try:
        _PROMISE_TOOK.pop(user or "default", None)  # ORW-1294: a new message ends last message's promise verdict, even when this one returns early
        _READ_OK.pop(user or "default", None)  # ORW-1069: and the mark that the reading was read
        _ASK_TOOK.pop(user or "default", None)  # ORW-1293
        from src import reading_intents as ri
        ri.clear(user)  # ORW-1300: and its invite / call-over / wait verdict
        from src import reading_call as rc
        if not rc.enabled() or not isinstance(text, str) or not text.strip():
            return False
        from src import reading_turn
        res = reading if reading is not None else await reading_turn.read_before_narrator(text, user, client_msg_id, sess=sess, previous_reply=previous_reply, call=call, engine=engine)
        if not isinstance(res, dict) or res.get("outcome") != "read":
            return False  # nothing read, or the call failed: the turn proceeds as it always did
        if isinstance(res.get("proposals"), list) and res["proposals"]:
            _READ_OK[user or "default"] = _msg_key(text)  # a real read: its promise act, or the lack of one, decides the player's own promise. An empty reading (no proposals at all) judged nothing: the belts still back-fill, as for a failed read
        if engine is None:
            from src import orwell_engine as engine  # type: ignore[no-redef]
        key = user or "default"
        from src import act_first as af
        memo = af.take_retry_memo(key, text, client_msg_id)
        if memo is not None:
            ri.put(user, text, res.get("proposals"), roster={}, here=None, retried=True)  # ORW-1300: no second wait, and no old gate re-reads the words
            af.put_stash(key, {"outcome": "retry-after-failure", "text": "", "done": [], "pending": [], "blocked": [],
                               "notes": list(memo.get("notes") or []) + ["The previous reply failed to reach the player. The change above is already in the game: voice it now, change nothing again."]})
            return True
        state = await engine.get_game_state(user=user)
        if not isinstance(state, dict) or state.get("started") is False:
            return False
        roster = {str(h.get("id")): str(h.get("name")) for h in (state.get("house") or []) if isinstance(h, dict) and h.get("id") and h.get("name") and str(h.get("status") or "active") in ("active", "jury")}  # ORW-1248: a juror is named too (askJuror asks one); the engine decides what any act toward them can do
        wa = await engine.whereabouts(user=user)
        here = (wa or {}).get("room") if isinstance(wa, dict) else None
        from src import orwell_player_move as pm
        pm._ON_THE_WAY.pop(user or "", None)  # ORW-1650: a new message: last turn's accepted walk is over (the follow slot that cleared it is gone)
        pm._DECIDED.discard(user or "")  # ORW-1300: last message's move verdicts are over (the old slots that cleared them stand down on an owned message)
        pm._ESCORT_DECLINED.pop(user or "", None)
        seen = ri.put(user, text, res.get("proposals"), roster=roster, here=here)  # ORW-1300
        note_statement(user, text, res.get("proposals"))  # ORW-781
        _note = getattr(engine, "note_source_read", None)
        if _note is not None:
            _note(user, client_msg_id, source_from(res.get("proposals"), roster=roster))  # ORW-1678: the engine's text resolvers for this message read the reading's source ask or answer, not the words
        _note_meeting = getattr(engine, "note_meeting_read", None)
        if _note_meeting is not None:
            _note_meeting(user, client_msg_id, meeting_from(res.get("proposals")))  # ORW-1300: the engine holds the meeting the reading says the player calls
        await dispose_promises(res.get("proposals") or [], user=user, text=text, roster=roster, client_msg_id=client_msg_id, engine=engine)  # ORW-1294: a promise needs no move; it never blocks one
        await dispose_stay(res.get("proposals") or [], user=user, text=text, client_msg_id=client_msg_id, engine=engine)  # ORW-1603: a plea to stay weighs into the partner's answer; it needs no move
        asks_first, asks_later = split_asks(res.get("proposals"))
        answered = await dispose_asks(asks_first, user=user, text=text, roster=roster, client_msg_id=client_msg_id, engine=engine)  # ORW-1293: like a promise, it needs no move
        from src import reading_accusations as ra  # ORW-1541: a confrontation, an accusation, a press or a secret put to use needs no move either; one said after the player's act is put where that act leaves them
        accuse_first, accuse_later = ra.split(res.get("proposals"), _NO_ACT)

        async def _accuse(items: list) -> int:
            return await ra.dispose(items, user=user, text=text, roster=roster, client_msg_id=client_msg_id, engine=engine, call=call, sess=sess)

        accused = await _accuse(accuse_first)
        alone_with = private_from(res.get("proposals") or [], roster=roster, here=here)
        if alone_with and here:
            ast = await engine.game_status(user=user)
            apend = ((ast or {}).get("pending") or {}) if isinstance(ast, dict) else {}
            if not (isinstance(apend, dict) and (apend.get("kind") or "").strip()) and await pm.private_ask(alone_with, roster[alone_with], None, text=text, here=here, user=user,
                                                                                                         client_msg_id=client_msg_id, engine=engine, previous_reply=previous_reply,
                                                                                                         about=private_about(res.get("proposals") or [], roster=roster, alone_with=alone_with)):
                await _accuse(accuse_later)
                ans_p = answer_from(res.get("proposals"), roster=roster)  # ORW-1248: "Yes, deal. Can we talk alone?" answers the offer too
                offer_p = state.get("openDealOffer") if isinstance(state, dict) else None
                if ans_p is not None and isinstance(offer_p, dict) and not state.get("openVotePitch"):
                    await _dispose_offer_answer(ans_p, offer_p, text=text, user=user, client_msg_id=client_msg_id, engine=engine, merge=True)
                ri.invite_disposed(user)
                if alone_with in pm.escort_declined_ids(user):
                    ri.refuse(user, alone_with)
                try:
                    from src import orwell_sync_ledger as _led
                    _led.note_counter(user, "reading-disposed", 1)
                    _led.note_counter(user, "reading-commit:private-talk", 1)  # ORW-1300: which kind the reading committed (the ledger row carries the turn id)
                except Exception:  # failsoft-ok: telemetry only
                    pass
                return True
        acts = acts_from(res.get("proposals") or [], roster=roster, here=here, company=company_room(wa))
        if not acts:
            answered += await dispose_asks(asks_later, user=user, text=text, roster=roster, client_msg_id=client_msg_id, engine=engine)
            accused += await _accuse(accuse_later)
            places = open_place(res.get("proposals"))
            if places:
                return await _ask_which_place(places, proposals=res["proposals"], roster=roster, wa=wa, text=text, user=user, client_msg_id=client_msg_id, previous_reply=previous_reply, engine=engine)
            if acts == [] and await dispose_privacy(res.get("proposals") or [], user=user, text=text, client_msg_id=client_msg_id, engine=engine):
                return True  # ORW-1523: asking for privacy moves nobody of the player's; no old move slot reads these words
            ans = answer_from(res.get("proposals"), roster=roster)
            offer = state.get("openDealOffer") if isinstance(state, dict) else None
            if ans is not None and isinstance(offer, dict) and not state.get("openVotePitch"):  # ORW-1248: a yes or no (with an offer AND a vote pitch standing, which one it answers is not known: the old paths) to the deal a houseguest put to the player
                ost0 = await engine.game_status(user=user)
                opend0 = ((ost0 or {}).get("pending") or {}) if isinstance(ost0, dict) else {}
                if not (isinstance(opend0, dict) and (opend0.get("kind") or "").strip() and opend0.get("kind") != "deal-offer"):
                    if await _dispose_offer_answer(ans, offer, text=text, user=user, client_msg_id=client_msg_id, engine=engine):
                        return True
            pitch = pitch_from(res.get("proposals") or [], roster=roster)
            if pitch is not None:
                pst = await engine.game_status(user=user)
                ppend = ((pst or {}).get("pending") or {}) if isinstance(pst, dict) else {}
                if not (isinstance(ppend, dict) and (ppend.get("kind") or "").strip()):  # a card decision open: the card owns the turn
                    return await _dispose_pitch(pitch, text=text, user=user, client_msg_id=client_msg_id, engine=engine)
            rec = other_from(res.get("proposals") or [], roster=roster) or pitch_other(res.get("proposals") or [], roster=roster)  # ORW-1248: a pitch no deal rule fits is recorded in the player's words
            if rec is not None:
                ost = await engine.game_status(user=user)
                opend = ((ost or {}).get("pending") or {}) if isinstance(ost, dict) else {}
                if not (isinstance(opend, dict) and (opend.get("kind") or "").strip()):
                    return await _record_other(rec, text=text, user=user, client_msg_id=client_msg_id, engine=engine, roster=roster)
            only_asking = (answered + accused) > 0 and all(isinstance(p, dict) and p.get("kind") in ("ask", "talk", *ra.KINDS) and "wait" not in p for p in res.get("proposals") or [])  # ORW-1293 / ORW-1541: "where did they go?", a confrontation or a press walks nobody
            if acts == [] and (only_asking or (seen["called"] and not seen["invite_left"] and not any(isinstance(p, dict) and p.get("private") for p in res.get("proposals") or []))):
                # ORW-1300: a plain call-over: the player stays where they are, so no old slot may read these words as a walk of theirs; the engine's other text resolvers still run
                extra = {"previous_reply": previous_reply} if previous_reply else {}
                await engine.resolve_player_move(text, f"move:{client_msg_id}" if client_msg_id else None, user=user, skip=["move", "bed"], **extra)
                pm._DECIDED.add(user or "")
                return True
            return False
        status = await engine.game_status(user=user)
        pend = ((status or {}).get("pending") or {}) if isinstance(status, dict) else {}
        if acts[0][0] == "escort":
            if (isinstance(pend, dict) and (pend.get("kind") or "").strip()) or not here:
                return False  # a card decision is open (it owns the turn) or no place is known: the old paths
            at = here
            for _tool, a in acts:  # ORW-1520: several invitees are asked one after another; only the first ask walks the player
                payload = await pm.escort_commit(a["id"], a["name"], a["room"], here=at, origin=here, user=user, engine=engine)
                if not payload:
                    if at == here and a is acts[0][1]:
                        return False
                    continue
                pm.apply_escort(user, payload, client_msg_id)
                if any(done[0] == "moveTo" for done in payload.get("done") or []):
                    at = a["room"]
            await dispose_asks(asks_later, user=user, text=text, roster=roster, client_msg_id=client_msg_id, engine=engine)
            await _accuse(accuse_later)
            ri.invite_disposed(user)
            for hid in pm.escort_declined_ids(user):
                ri.refuse(user, hid)
            try:
                from src import orwell_sync_ledger as _led
                _led.note_counter(user, "reading-disposed", 1)
                _led.note_counter(user, "reading-commit:escort", 1)  # ORW-1300: which kind the reading committed (the ledger row carries the turn id)
            except Exception:  # failsoft-ok: telemetry only
                pass
            return True
        if any(a[0] == "follow" for a in acts):
            if isinstance(pend, dict) and (pend.get("kind") or "").strip():
                return False  # a card decision is open: the card owns the turn
            asked_by = state.get("openTalkAsk")
            if isinstance(asked_by, dict) and isinstance(asked_by.get("from"), dict):  # ORW-1520: following the one who asked for a word is saying yes: their ask says where
                acts = [("followInvite", {"id": a[1]["id"], "room": asked_by.get("room"), "source": "ask"}) if a[0] == "follow" and a[1]["id"] == str(asked_by["from"].get("id")) else a for a in acts]
            elif any(a[0] == "follow" for a in acts):  # ORW-1660: a yes to a houseguest in the room whose last line invited the player: the standing invitation says where, whether or not the reading named a room
                inv = await pm.invite_context(text, user, previous_reply, engine=engine, state=state, status=status, wa=wa)
                if isinstance(inv, dict) and inv.get("room"):
                    acts = [("followInvite", {"id": a[1]["id"], "room": inv["room"], "source": inv.get("source") or "reply"}) if a[0] == "follow" and a[1]["id"] == str(inv.get("id")) else a for a in acts]
        from src.agent_loop import _bedtime_board_allows, _nap_hours_from_text, _season_room_names
        if any(a[0] == "turnIn" for a in acts) and not _bedtime_board_allows(status):
            if _daytime_nap_allowed(status):  # ORW-1552: lying down in the day is a nap (the engine decides how long they really sleep)
                hours = _nap_hours_from_text(text)
                acts = [("nap", {} if hours is None else {"hours": hours}) if a[0] == "turnIn" else a for a in acts]
            else:
                acts = [a for a in acts if a[0] != "turnIn"]  # the board does not allow a night's sleep just now: the engine's own rule, not a pattern
            if not acts:
                return False
        from routes import chat_helpers as _ch
        names = _season_room_names(user) or _ch.room_names_of(wa)
        nameless = any(isinstance(p, dict) and p.get("kind") == "search" and not ((p.get("targets") or {}).get("ids")) for p in res.get("proposals") or [])
        if not checked_acts(acts, text=text, here=here, names=names, roster=roster, pending_kind=(pend.get("kind") or "").strip() if isinstance(pend, dict) else "",
                            company=company_room(wa) if nameless else None):
            try:
                from src import orwell_sync_ledger as _led
                _led.note_counter(user, "reading-dispose-check-dropped", 1)
            except Exception:  # failsoft-ok: telemetry only
                pass
            logger.info("[reading-dispose] act-first fact checks dropped %s: the ordinary paths run", [a[0] for a in acts])  # no content
            return False
        present_before = (wa or {}).get("present") if isinstance(wa, dict) else None
        here_before = {p.get("id") for p in (present_before or []) if isinstance(p, dict) and not p.get("outOfEarshot")}
        await pm.commit_acts(acts, text=text, user=user, client_msg_id=client_msg_id, engine=engine, here=here, names=names, ctx={"roster": roster},
                             previous_reply=previous_reply, outcome="reading")
        ans2 = answer_from(res.get("proposals"), roster=roster)  # ORW-1248: "Yes, deal. I head to the kitchen." is a walk AND an answer: the answer is recorded too
        offer2 = state.get("openDealOffer") if isinstance(state, dict) else None
        if ans2 is not None and isinstance(offer2, dict) and not state.get("openVotePitch") and not (isinstance(pend, dict) and (pend.get("kind") or "").strip() and pend.get("kind") != "deal-offer"):
            await _dispose_offer_answer(ans2, offer2, text=text, user=user, client_msg_id=client_msg_id, engine=engine, merge=True)
        pitch2 = pitch_from(res.get("proposals") or [], roster=roster) if ans2 is None else None  # ORW-1629: "I head to the kitchen. Deal: ..." is a walk AND a new pitch: the pitch is put to the engine too, not swallowed by the move
        if pitch2 is not None and not (isinstance(pend, dict) and (pend.get("kind") or "").strip()):
            props = [x for x in (res.get("proposals") or []) if isinstance(x, dict)]
            i_move = next((i for i, x in enumerate(props) if x.get("kind") in ("move", "search", "follow", "call-over")), len(props))  # any act that changes where the player is
            i_pitch = next((i for i, x in enumerate(props) if x.get("kind") == "pitch"), -1)
            said_before = i_pitch < i_move  # said before the walk: heard by who was there; said after it: by who is there now (the engine's own whereabouts)
            who = [pitch2["id"]] if pitch2.get("id") else list(pitch2.get("ids") or [])
            if said_before and present_before is not None and not all(w in here_before for w in who):
                pass  # not in earshot when it was said: nothing is struck with someone who did not hear it
            else:
                kept = af.peek_stash(user)
                if await _dispose_pitch(pitch2, text=text, user=user, client_msg_id=client_msg_id, engine=engine, present_before=present_before if said_before else None):
                    af.merge_stash_over(user, kept)  # the pitch's answer joins the walk's stash (a queued nap, moves, notes) instead of replacing it
                    af.put_commit_memo(user or "default", client_msg_id, (af.peek_stash(user) or {}).get("notes") or [])
        await dispose_asks(asks_later, user=user, text=text, roster=roster, client_msg_id=client_msg_id, engine=engine)
        await _accuse(accuse_later)
        pm._DECIDED.add(user or "")  # the post-reply move belt never writes a second, different move over this verdict
        try:
            from src import orwell_sync_ledger as _led
            _led.note_counter(user, "reading-disposed", len(acts))
            for _a in acts:
                _led.note_counter(user, "reading-commit:act-" + str(_a[0]), 1)  # ORW-1300: one per committed act, by its tool name
        except Exception:  # failsoft-ok: telemetry only
            pass
        logger.info("[reading-dispose] acts=%s user=%s", [a[0] for a in acts], user)  # no content
        return True
    except Exception as exc:  # failsoft-ok: the old paths run
        try:
            from src import reading_intents as _ri_x
            _ri_x.clear(user)  # ORW-1300: a half-disposed reading never silences the old gates
            from src import log_rings
            log_rings.record_soft_failure("reading-dispose:failed", exc, corrected="the ordinary move paths run", user=user)
        except Exception:  # failsoft-ok: the recorder itself is down; the WARN below carries the failure
            logger.warning("[reading-dispose] failed (fail-soft): %s", type(exc).__name__)
        return False

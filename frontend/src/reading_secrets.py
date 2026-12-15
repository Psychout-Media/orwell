"""ORW-1541 (second slice): drawing a houseguest out, outing a secret and trading one, put to the engine from the reading before the narrator writes (``reading_accusations.dispose`` calls `act`).

- ``confide``: the player draws ONE houseguest, within earshot, out about themselves. The engine's `confide` alone decides whether they open up, how much and what they say; whether it is true never reaches the narrator.
- ``expose``: the player tells the room something about ONE houseguest that the player has learned. It needs listeners (the belts' own rule), and the engine's `exposeSecret` decides what comes of it.
- ``trade``: the player offers ONE houseguest, within earshot, something learned about somebody ELSE for something back. The engine's `tradeSecret` decides whether they bite.

WHICH learned fact is meant is picked by the model, by meaning, from the player's OWN knowledge. None fits, or two different ones could: nothing is committed. An invented claim (a bluff) is put to the engine only when the reading flags it AND no learned fact fits; the engine alone rolls whether it holds and never tells the narrator. Each act answers ``(tool, args, note, result, keys)``, `keys` being the (tool, ids) under which a repeat of the same act in this message gets this answer, or None when nothing was put to the engine.
"""
from __future__ import annotations

from typing import Any, Awaitable, Callable, Optional

KINDS = ("confide", "expose", "trade")

#: (candidate facts, what the player is doing with it) -> the picked fact id or None
Pick = Callable[[list, str], Awaitable[Optional[str]]]


def _learned_about(visible: Any, subjects: list, to: str, roster: dict) -> dict:
    """{fact id: (content, subject)} the player could hand to `to`: learned, about one of `subjects`, and `to` is no party to it."""
    from src import reading_accusations as ra
    from src import secret_belt_gates as sbg
    out: dict = {}
    for hid in subjects:
        for fid, content in ra.candidates(visible, hid, roster[hid]):
            if sbg.trade_refusal({"subject": hid, "content": content}, to, roster, None) is None:
                out.setdefault(fid, (content, hid))
    return dict(list(out.items())[-ra.MAX_FACTS:])


def _confide_note(name: str, res: dict) -> str:
    head = f"The player drew {name} out to open up. The game has answered. "
    content = str(res.get("content") or "").strip()[:600]
    if res["disclosed"] and content:
        return head + f"{name} opens up ({res.get('tier') or 'a little'}) and tells the player this: \"{content}\" Voice it in {name}'s own manner, exactly that and nothing more."
    if res["disclosed"]:
        return head + f"{name} opens up a little but names nothing new. Voice that in their own manner."
    return head + f"{name} does NOT open up this time. Voice them holding back in their own manner; give no reason and hint at nothing."


def _expose_note(name: str, matter: str, res: dict) -> Optional[str]:
    head = f"The player told the room this about {name}: \"{matter}\". The game has answered. "
    if res.get("exposed") is True:
        return head + f"It is OUT: {res.get('subjectImpactNarratable') or 'the house has heard it'}. Voice {name} and whoever is there taking it, each in their own manner; add nothing to what was told."
    if res.get("refused") == "already-spent":
        return head + "It is already out in the open: play it as old news that changes nothing."
    if res.get("refused") == "capped":
        return head + "Nobody takes it up this time: play it as falling flat, and give no reason."
    return None


def _trade_note(name: str, matter: str, res: dict) -> Optional[str]:
    head = f"The player offered {name} this, wanting something back for it: \"{matter}\". The game has answered. "
    if res.get("accepted") is True:
        return head + f"{name} TAKES it and now knows it. Voice them agreeing to the one favour asked, in their own manner; it is no standing deal and nothing more is promised."
    if res.get("refused") in ("declined", "already-spent", "capped"):
        return head + f"{name} does NOT bite and gives nothing for it. Voice that in their own manner; give no reason."
    return None


async def act(proposal: dict, ids: list, *, here: set, engine: Any, user: Optional[str], roster: dict, pick: Pick, idem: Optional[str]) -> Optional[tuple]:
    """Put one proposed act to the engine, ids only. None: nothing was committed (nobody, or several, named; no listener; nothing learned or an unclear matter; the engine had no answer)."""
    kind = proposal.get("kind")
    about = proposal.get("secretAbout")
    if kind == "trade":
        ids = [i for i in ids if i != about]
    if len(ids) != 1:
        return None
    npc = ids[0]
    if kind == "confide":
        if npc not in here:
            return None
        res = await engine.confide(npc, user=user, idempotency_key=idem)
        if not isinstance(res, dict) or res.get("error") or not isinstance(res.get("disclosed"), bool):
            return None
        res = {k: v for k, v in res.items() if k != "truthful"}  # ORW-584 (Vault Wall)
        return "confide", {"npcId": npc}, _confide_note(roster[npc], res), res, [("confide", [npc])]
    from src import reading_accusations as ra
    from src import secret_belt_gates as sbg
    if kind == "expose":
        if sbg.expose_refusal({}, roster, here) is not None:
            return None
        facts = dict(ra.candidates(await engine.get_visible_state(user=user), npc, roster[npc]))
        fid = await pick(list(facts.items()), "telling the room, to turn people on them")
        if fid is None:
            if proposal.get("bluff") is not True or facts:  # ORW-1629: a bluff only when the player has NO learned fact it could be; an ambiguous or failed pick is not "nothing fits"
                return None
            res = await engine.expose_secret(bluff=True, subject=npc, user=user, idempotency_key=idem)
            note = _expose_note(roster[npc], "something they have been hiding", res) if isinstance(res, dict) and not res.get("error") else None
            return None if note is None else ("exposeSecret", {"bluff": True, "subject": npc}, note, res, [("exposeSecret", [npc])])
        res = await engine.expose_secret(fact_id=fid, subject=npc, user=user, idempotency_key=idem)
        note = _expose_note(roster[npc], facts[fid], res) if isinstance(res, dict) and not res.get("error") else None
        # another fact about the same houseguest, named by a later call in this message, is the same outing
        return None if note is None else ("exposeSecret", {"factId": fid}, note, res, [("exposeSecret", [i]) for i in (npc, *facts)])
    if npc not in here:
        return None
    subjects = [about] if about in roster else [h for h in roster if h != npc]
    learned = _learned_about(await engine.get_visible_state(user=user), subjects, npc, roster)
    fid = await pick([(f, c) for f, (c, _s) in learned.items()], "offering it to a houseguest for something in return")
    if fid is None:
        if proposal.get("bluff") is not True or learned or about not in roster or about == npc:  # ORW-1629: same: only with no learned fact to pick from
            return None
        res = await engine.trade_secret(npc, bluff=True, subject=about, user=user, idempotency_key=idem)
        note = _trade_note(roster[npc], "something about " + roster[about], res) if isinstance(res, dict) and not res.get("error") else None
        return None if note is None else ("tradeSecret", {"bluff": True, "subject": about, "toNpcId": npc}, note, res, [("tradeSecret", [npc])])
    content, subject = learned[fid]
    res = await engine.trade_secret(npc, fact_id=fid, subject=subject, user=user, idempotency_key=idem)
    note = _trade_note(roster[npc], content, res) if isinstance(res, dict) and not res.get("error") else None
    return None if note is None else ("tradeSecret", {"factId": fid, "toNpcId": npc}, note, res, [("tradeSecret", [npc])])

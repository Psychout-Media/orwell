"""ORW-1558: a speaker line for a person who is not in the game's cast never reaches the player.

On a rehearsal premiere turn with nobody due to arrive, the narrator made up a houseguest and spoke as them for several turns. The prompt rules forbade it; nothing held them. This reads the
narrator's OWN reply (never the player's message) one line at a time: a line that opens with a speaker tag (`@[Name] - ...`), or with a bare `First Last - "..."` head, whose name is not
someone in this game, is removed whole before it is shown. Production's own voices (the host, the producers, Big Brother) and the season's producer persona stay.

Closed set only (who exists). Fail-open: with no readable cast nothing is removed."""
from __future__ import annotations

import re
import unicodedata
from typing import Iterable, List, Optional, Tuple

_LEAD = r"^[ \t]*(?:>[ \t]*)?(?:\*{1,3}|_)?"
_TAG_HEAD_RE = re.compile(_LEAD + r"@\[([^\]\n]{1,60})\]")
# The untagged form needs two or three capitalised words, a dash and an opening quote mark, so ordinary narration never matches.
_BARE_HEAD_RE = re.compile(_LEAD + r"([A-Z][\w'’\-]+(?:[ \t]+[A-Z][\w'’.\-]*){1,2})(?:\*{1,3}|_)?[ \t]*(?:[—–]|--|[ \t]-[ \t])[ \t]*(?:\*{1,3}|_)?[\"“]")
_NOT_A_FIRST_NAME = frozenset("the a an this that these those his her their your our my you i we he she they it and but or then now so as when while after before".split())
# Voices that are not houseguests.
_PRODUCTION_WORDS = frozenset(("host", "production", "producer", "producers", "announcer", "narrator"))
_OTHER_VOICES = frozenset(("you", "voice", "voices", "diary room", "everyone", "everybody", "all", "houseguests", "house", "room", "group", "someone"))


def _fold(name: str) -> str:
    text = unicodedata.normalize("NFKD", str(name or "")).replace("’", "'")
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def _tokens(name: str) -> set:
    return {t for t in re.findall(r"[^\W_]+(?:['\-][^\W_]+)*", _fold(name)) if len(t) > 1}


def is_known(name: str, cast: Iterable[str]) -> bool:
    """Is this speaker name someone who may speak: a cast member (full, first, last or nickname) or a production voice."""
    bare = re.split(r"[,(]", str(name or ""), maxsplit=1)[0].strip()
    folded = re.sub(r"^(?:the|a|an)\s+", "", _fold(bare).strip(" *_.:"))
    if not folded or folded in _OTHER_VOICES or "big brother" in folded or _PRODUCTION_WORDS & _tokens(folded):
        return True
    members = [_tokens(c) for c in cast]
    for form in (bare, re.sub(r"[\"“”][^\"“”]*[\"“”]|(?<!\w)'[^']*'(?!\w)", " ", bare)):  # as written, then without a quoted nickname
        want = _tokens(form)
        if not want or any(want <= m for m in members):
            return True
    return False


def head_name(line: str) -> Optional[str]:
    """The speaker this line opens as, or None."""
    m = _TAG_HEAD_RE.match(line)
    if m:
        return m.group(1).strip()
    m = _BARE_HEAD_RE.match(line)
    if m and m.group(1).split()[0].casefold() not in _NOT_A_FIRST_NAME:
        return m.group(1).strip()
    return None


async def cast_names(owner) -> Optional[List[str]]:
    """Everyone in this game (arrived or not), the player and the producer persona. None when it cannot be read (then nothing is removed)."""
    from src import orwell_engine
    pc = await orwell_engine.pipeline_cast(user=owner)
    if not isinstance(pc, dict) or not pc.get("started"):
        return None
    names = [h["name"] for h in pc.get("house") or [] if isinstance(h, dict) and isinstance(h.get("name"), str)]
    if not names:
        return None
    state = await orwell_engine.get_game_state(user=owner)
    player = (state or {}).get("player") if isinstance(state, dict) else None
    if not isinstance(player, dict) or not player.get("name"):
        return None
    names.append(str(player["name"]))
    from routes import chat_helpers
    producer = chat_helpers.last_framed_producer_name(owner)
    if producer:
        names.append(str(producer))
    return names


async def screen(owner, text: str, carry: dict) -> Tuple[str, str, List[str]]:
    """(kept text, removed text, removed speakers) for one streamed chunk. `carry` is the round's state: whether the last chunk ended mid-line, whether that line is being removed, and the cast."""
    kept: List[str] = []
    removed: List[str] = []
    who: List[str] = []
    for line in (text or "").splitlines(keepends=True):
        name = head_name(line)
        if not carry.get("mid") or (carry.get("drop") and name):
            carry["drop"] = False
            if name:
                if carry.get("cast") is None:
                    carry["cast"] = await cast_names(owner)
                if carry["cast"] and not is_known(name, carry["cast"]):
                    carry["drop"] = True
                    who.append(name)
        (removed if carry.get("drop") else kept).append(line)
        carry["mid"] = not line.endswith("\n")
        if not carry["mid"]:
            carry["drop"] = False
    return "".join(kept), "".join(removed), who

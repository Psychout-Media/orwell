"""ORW-1330 (TC-7.6): how much of each per-turn data block the narrator's shown reply used, as counts for the season accuracy report
(``orwell_accuracy_report.season_block_use`` sums them; it is loaded by file path, so the block ids are kept in step by a test, not an import).

The card keeps a data block only if measured use justifies it, and Overseer A picks ORW-1328's cuts by this evidence. Counts only: no text leaves this module.
A block is found in what the narrator was served this turn (the moment's system prompt and the Show Brief) by its header, and its items are its "- " lines
up to the next blank line. An item counts as used when the shown reply shares USE_RUN consecutive words with it (lower-cased; punctuation dropped; I/you, my/your and
the like compare as one word, since a line said back flips them), which
catches a quoted promise, a fact restated or a canon detail repeated, and ignores a lone name or a common word. For ALREADY USED a "use" is a repeat of
something the block asked the narrator to vary, so its rate reads the other way (lower is better); the report says so.

Per turn, per block served: ``block-sent:<id>`` (items served) and ``block-used:<id>`` (items the reply used; absent when none). Never raises.
"""
from __future__ import annotations

import re
import threading
from typing import Dict, List, Optional

#: (id, header prefix). Ids are short so two counters per block stay well under the turn row's name cap.
BLOCKS = (
    ("canon", "4. CANON"),
    ("threads", "5. OPEN THREADS"),
    ("open", "6. OPEN BETWEEN"),
    ("used", "7. ALREADY USED"),
    ("learned", "WHAT YOU'VE LEARNED"),
)
#: words in a row an item and the reply must share for the item to count as used
USE_RUN = 4

_WORD = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
_LOCK = threading.Lock()
_SERVED: Dict[str, Dict[str, List[str]]] = {}
_MAX_SERVED = 256   # live (user, session) turns waiting for their post-turn count; far above the concurrent turns of one front end


def _key(user, session_id=None) -> str:
    # Per user AND chat session: two windows on one game frame their own turns, and one window's served blocks must never be scored against the other's reply.
    return "%s|%s" % (user or "default", session_id or "")


def parse_blocks(text: Optional[str]) -> Dict[str, List[str]]:
    """The kept blocks in one served text: {id: [item text, ...]}, only blocks with at least one item."""
    out: Dict[str, List[str]] = {}
    if not isinstance(text, str) or not text:
        return out
    lines = text.split("\n")
    for i, raw in enumerate(lines):
        head = raw.strip()
        bid = next((b for b, prefix in BLOCKS if head.startswith(prefix)), None)
        if not bid:
            continue
        items: List[str] = []
        for nxt in lines[i + 1:]:
            s = nxt.strip()
            if not s:
                break
            if any(s.startswith(p) for _, p in BLOCKS):
                break
            if s.startswith("- "):
                items.append(s[2:].strip())
        if items:
            out.setdefault(bid, []).extend(items)
    return out


#: first and second person flip when a line is said back ("I will keep your name" -> "you will keep my name"), so they compare as one word
_PERSON = {"i", "me", "my", "mine", "myself", "you", "your", "yours", "yourself", "we", "us", "our", "ours", "i'm", "you're", "i'll", "you'll", "i've", "you've", "i'd", "you'd"}


#: third-person possessives: the engine folds her/his to "their" in a habit key (narrationUsage.ts POSSESSIVE), so a reply's "her glass" is "their glass"
_POSSESSIVE = {"her", "his", "their"}
#: the name slot of an ALREADY USED shape (narrationUsage.ts `shown`: a folded name becomes "<name>"); it stands for any one word of the reply
_SLOT = "\x00"
#: narrationUsage.ts NU_PHRASE_MAX: a habit key this long may end in a word cut mid-way
_PHRASE_MAX = 40


def _words(text: str) -> List[str]:
    t = (text or "").replace("\u2019", "'").replace("\u2018", "'")   # a model's curly apostrophe (you\u2019ll) is the item's straight one (you'll)
    return ["~" if w in _PERSON else "^" if w in _POSSESSIVE else w for w in _WORD.findall(t.lower())]


def _frag_words(frag: str) -> List[str]:
    """A fragment's words, with "<name>" as a slot, and a last word dropped when the shape is at the engine's clip length (it may be cut mid-word)."""
    parts = re.split(r"<name>", frag or "", flags=re.I)
    w: List[str] = []
    for i, part in enumerate(parts):
        if i:
            w.append(_SLOT)
        w.extend(_words(part))
    if len(frag or "") >= _PHRASE_MAX and len(w) > 1 and w[-1] != _SLOT:
        w = w[:-1]
    return w


def _ends(reply_words: List[str], w: List[str], i: int) -> set:
    """Where `w` can end when it starts at reply_words[i] (a name slot takes one or two words: the engine folds "{n} {n}" into one slot)."""
    pos = {i}
    for a in w:
        nxt = set()
        for p in pos:
            if a == _SLOT:
                nxt.update(q for q in (p + 1, p + 2) if q <= len(reply_words))
            elif p < len(reply_words) and reply_words[p] == a:
                nxt.add(p + 1)
        pos = nxt
        if not pos:
            break
    return pos


def _seq_at(reply_words: List[str], w: List[str], i: int) -> bool:
    return bool(_ends(reply_words, w, i))


_QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"|\u201c([^\u201d]*)\u201d')
_LEAD = re.compile(r"^([A-Z][^:]{0,40}):\s+(\S.*)$")   # "<Name>: what they said of their own life" (a CANON biography line)
_THREAD = re.compile(r"^a (promise) you owe (.+?):|^a (deal) with (.+?):")
_THREAD_WORDS = {"promise": ("promise", "promised", "owe", "owed"), "deal": ("deal", "arrangement", "agreement", "pact", "bargain")}


def _fragments(item: str, block: Optional[str]) -> List[str]:
    """The parts of an item a reply would actually use, each matched on its own (a run never spans two quotes):
    OPEN BETWEEN: the said text, its first quote (not the "you heard <Name> say (kind)" frame, not a status note in a later quote);
    ALREADY USED: each quoted shape it lists;
    WHAT YOU'VE LEARNED: its quotes, else the statement of a "<Name>: ..." line (never the "(how it sounded: ...)" frame);
    CANON: the statement of a "<Name>: ..." biography line, or the whole room detail;
    anything else: the whole item."""
    item = item or ""
    q = [a or b for a, b in _QUOTED.findall(item)]
    if block == "open" and q:
        return q[:1]
    if block in ("used", "learned") and q:
        return q
    m = _LEAD.match(item) if block in ("canon", "learned") else None
    if m and len(m.group(1).split()) <= 4:
        return [re.sub(r"\s*\((?:how it sounded|what carried)[^)]*\)\s*$", "", m.group(2))]
    return [item]


#: a fragment shorter than the run counts whole only with this many words that are not I/you or a name slot ("yes", "I'm in" alone match too much)
_SHORT_MIN = 2
_SENTENCE = re.compile(r"[^.!?\n]+")


def _fragment_used(frag: str, reply_words: List[str], have: set, run: int, block: Optional[str] = None, reply: str = "") -> bool:
    """A fragment of `run` words or more: one of its runs is in the reply. A shorter one, with at least _SHORT_MIN real words: all of it, in order;
    for an ALREADY USED opener or closer (`block="edge"`) only at the start or the end of a sentence of the reply."""
    w = _frag_words(frag)
    if not w:
        return False
    if len(w) >= run and _SLOT not in w:
        return bool(_runs(w, run) & have)
    if len(w) >= run:
        return any(_seq_at(reply_words, w[j:j + run], i) for j in range(len(w) - run + 1) for i in range(len(reply_words)))
    if sum(1 for x in w if x not in ("~", _SLOT)) < _SHORT_MIN:
        return False
    if block == "edge":
        for sent in _SENTENCE.findall(reply or ""):
            sw = _words(sent)
            if _seq_at(sw, w, 0) or any(len(sw) in _ends(sw, w, i) for i in range(len(sw))):
                return True
        return False
    return any(_seq_at(reply_words, w, i) for i in range(len(reply_words)))


def _thread_used(item: str, reply_lower: str, reply_words: set) -> bool:
    """OPEN THREADS lines are a frame and a status ("a deal with <Name>: still standing"): a reply that acts on one names the counterpart and the kind of
    tie, not four of those words in a row. Used: a name word of the counterpart AND a word for that kind of tie are both in the reply."""
    m = _THREAD.match(item or "")
    if not m:
        return False
    kind = m.group(1) or m.group(3)
    who = (m.group(2) or m.group(4) or "").lower()
    names = [w for w in _WORD.findall(who) if len(w) >= 2]   # first names can be two letters, and the narrator uses first names
    return bool(names) and any(n in reply_words for n in names) and any(k in reply_words for k in _THREAD_WORDS[kind])


def _runs(words: List[str], n: int) -> set:
    return {tuple(words[i:i + n]) for i in range(len(words) - n + 1)}


def items_used(items: List[str], reply: str, run: int = USE_RUN, block: Optional[str] = None) -> int:
    """How many items the reply used. OPEN THREADS (`block="threads"`): the counterpart and the kind of tie are named. Every other block: the item's
    fragments (`_fragments`) shares `run` consecutive words with the reply (a shorter fragment: all of it) (first and second person compare as one word)."""
    words = _words(reply)
    if block == "threads":
        ws = set(words)
        return sum(1 for it in items if _thread_used(it, (reply or "").lower(), ws))
    have = _runs(words, run)
    def edge(it: str) -> Optional[str]:   # "Openings used" / "Scenes ended" shapes sit at a sentence edge; gestures sit anywhere
        return "edge" if block == "used" and re.match(r"(Openings used|Scenes ended):", it or "") else block
    return sum(1 for it in items if any(_fragment_used(f, words, have, run, edge(it), reply or "") for f in _fragments(it, block)))


def note_served(user, text: Optional[str], *, reset: bool = False, session_id=None) -> None:
    """Remember the kept blocks served to the narrator this turn. `reset` starts the turn (the moment prompt); later texts (the brief) add to it."""
    try:
        found = parse_blocks(text)
        with _LOCK:
            k = _key(user, session_id)
            cur = {} if reset else _SERVED.get(k, {})
            for bid, items in found.items():
                cur.setdefault(bid, []).extend(items)
            _SERVED.pop(k, None)   # re-inserted last, so the oldest entry is first
            if cur:
                _SERVED[k] = cur
                while len(_SERVED) > _MAX_SERVED:   # a session whose turn never reached the post-turn check must not stay forever
                    _SERVED.pop(next(iter(_SERVED)))
    except Exception:  # noqa: BLE001 - failsoft-ok: a measurement must never touch the turn
        pass


def count_turn(user, reply: Optional[str], note, session_id=None) -> Dict[str, Dict[str, int]]:
    """Post-turn: count each served block's items and how many the shown reply used, through `note(user, name, n)`; forget the turn. Returns the counts."""
    out: Dict[str, Dict[str, int]] = {}
    try:
        with _LOCK:
            served = _SERVED.pop(_key(user, session_id), None)
        if not served or not reply:
            return out
        for bid, items in served.items():
            used = items_used(items, reply, block=bid)
            out[bid] = {"sent": len(items), "used": used}
            note(user, "block-sent:" + bid, len(items))
            note(user, "block-used:" + bid, used)
    except Exception:  # noqa: BLE001 - failsoft-ok: a measurement must never touch the turn
        pass
    return out


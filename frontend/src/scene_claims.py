"""ORW-1382: the scene breaker's predicate rebuilt on the engine's ROSTER and a CLOSED set of claim forms (not on word lists around the words).

A claim here is: a houseguest NAMED from the engine's roster + a closed result verb in one of a few fixed forms ("<name> was voted out", "the house voted <name> out", "<name> won HOH",
"<name> was nominated", "<name> won the veto"), asserted in the NARRATOR's voice (outside any quotation), as a plain present, past or perfect statement. It is a contradiction when the
engine's board does not hold it (the named person is not on the evicted list, is not a nominee, is not the HOH, does not hold the veto). Everything else, a negation ("nobody has been voted
out yet"), a condition, a question, a plan or fear, a memory of another week, a report of what someone said, is NOT a claim: it is never a finding. No form is a pattern that removes text; this
module only DESCRIBES claims. Pure: no read, no ledger, no cut. Invented names in tests; roles only in the engine."""
from __future__ import annotations

import re
from typing import NamedTuple, Optional

KIND_FACT_KEY = {"evicted": "evicted", "nominated": "nominees", "removed": "nominees", "hoh": "hoh", "veto": "veto_decision"}


class RosterClaim(NamedTuple):
    sentence: str
    span: "tuple[int, int]"
    kind: str  # evicted | nominated | hoh | veto
    name: str


# The narrator's own voice: every quoted span (straight or curly double quotes) is blanked to spaces (same length), a quote left open blanks to the end.
_SQUOTE = re.compile(r"(?<![\w])['‘](?=\w)[^\n]*?(?<=[\w.,!?…])['’](?!\w)")


def narration_only(text: str) -> str:
    """The text with every quoted span blanked, double quotes (straight or curly) first, then single-quoted speech ('...') on each line."""
    return "\n".join(_SQUOTE.sub(lambda m: " " * len(m.group(0)), ln) for ln in _narration_double(text).split("\n"))


def _narration_double(text: str) -> str:
    out, open_q = [], False
    for ch in text:
        if ch == '"':
            out.append(" ")
            open_q = not open_q
        elif ch == "“":
            out.append(" ")
            open_q = True
        elif ch == "”":
            out.append(" ")
            open_q = False
        else:
            out.append(" " if open_q and ch != "\n" else ch)
    return "".join(out)


_NEG = re.compile(r"\b(?:not|never|nobody|no\s+one|none|neither|nor|yet|without|hardly|barely)\b|n['’]t\b", re.IGNORECASE)
_MODAL = re.compile(r"\b(?:if|unless|whether|suppose|supposing|imagine|assuming|would|could|might|may|should|shall|will|gonna|going\s+to|about\s+to|until|whenever|whoever|"
                    r"wants?|wanted|plans?|planned|hopes?|hoped|tr(?:y|ies|ied|ying)|wish(?:es)?|expects?|fears?|feared|dreads?|dreaded|worr(?:y|ies|ied|ying)|afraid|scared|wonder(?:s|ed|ing)?)\b|['’]ll\b",
                    re.IGNORECASE)
_PAST_WEEK = re.compile(r"\b(?:last\s+(?:week|season|year|time)|earlier|before|previously|once|used\s+to|in\s+week\s+\w+|weeks?\s+ago|the\s+week\s+before|back\s+then)\b", re.IGNORECASE)
# a rumour or a bet is not the narrator's claim; a houseguest TELLING the room is (the reviews label "Bo tells everyone the house voted X out" a contradiction)
_REPORT = re.compile(r"\b(?:heard|hears?|rumou?rs?|rumou?red|gossip\w*|word\s+(?:in|around|is|has)\b|bets?|bet|wagers?|guess(?:es)?|assume[sd]?|suspects?|pretend\w*|imagin\w*|remember\w*|recall\w*)", re.IGNORECASE)
_FICTION = re.compile(r"\b(?:dream\w*|nightmare\w*|imagin\w*|pretend\w*|jok(?:es|ed|ing|ingly)|kidding|mimick?\w*|twice|thrice|each\s+time|in\s+(?:her|his|their|my|your)\s+head|hypothetical\w*)\b", re.IGNORECASE)  # in the claim's own clause, before or after
# a title cannot be won twice, and "last season" / "that other show" is another game: these read anywhere in the sentence, not only before the result verb
_WHOLE_SENTENCE = re.compile(r"\b(?:twice|thrice|each\s+time|last\s+(?:season|year)|previous\s+season|(?:that|the)\s+other\s+show|another\s+(?:season|show))\b", re.IGNORECASE)
_SENT = re.compile(r"(?:[^.!?\n]|[.!?]+(?=\s*[a-z]))+[.!?]*|\n")  # a "!" or "?" followed by a lowercase word is an attribution ("Cy Moss wins HOH! he jokes, mimicking the host"), not a sentence end


def _name_re(aliases) -> str:
    """The person as the narrator may name them: the full name, and the first or last name alone when it is unique on the roster. Case-SENSITIVE ("Hope" the name, not "hope" the verb)."""
    alts = "|".join(re.escape(a) for a in sorted(set(aliases), key=len, reverse=True))
    return r"(?<![\w'’])(?-i:(?:" + alts + r"))(?![\w'’])"


def _forms(aliases):
    n = _name_re(aliases)
    appos = r"(?:,[^,.;:!?\n]{1,40},)?"  # an appositive: "Ana Reed, quiet as ever, was voted out"
    pre = r"(?<![\w'’])"
    # the object of the verb must be the GAME ("voted out of the house", "evicted from the game"): "voted out of a card game" or "evicted from the kitchen" is not a result of the vote
    # the claim must END where a result ends: "...house." / "...house and never looked back" / "...house in the opening hour"; "game of cards", "house band", "house of cards", "as the cook" do not
    end = (r"(?=\s*(?:[.,;:!?\u2014\u2013]|$|\s(?:and|but|by|with|tonight|today|then|that|after|before|while|so|yet|last|never|without|in|on|at|during|within|an|a|this|yesterday|earlier|just)\b))")
    tail = r"(?!\s+(?:of|from)\s+(?!the\s+(?:big\s+brother\s+)?(?:house|game|show)\b" + end + r"))(?!\s+(?:as|into|for|to)\b)"
    evict_verb = r"(?:voted\s+out|evicted)" + tail
    house = r"(?:the\s+house|the\s+houseguests|everyone|everybody|the\s+others|they|the\s+vote|america|the\s+jury)"
    be = r"(?:was|is|has\s+(?:just\s+)?been|had\s+been|got|gets)"
    adv = r"(?:(?:\w+ly|just|now|also)\s+)*"
    hoh_w = r"(?:head\s+of\s+household|hoh)\b"
    I = re.IGNORECASE
    return [
        ("evicted", re.compile(pre + n + appos + r"\s+" + be + r"\s+" + adv + evict_verb, I)),
        ("evicted", re.compile(pre + house + r"\s+(?:has\s+|have\s+|had\s+)?(?:(?:already|just|finally)\s+)?(?:voted\s+|evicted\s+)" + n + r"(?:\s+out)?" + tail, I)),
        ("evicted", re.compile(pre + house + r"\s+(?:has\s+|have\s+|had\s+)?voted\s+out\s+" + n, I)),
        ("evicted", re.compile(pre + n + r"\s+(?:is|was)\s+out\s+of\s+the\s+(?:big\s+brother\s+)?(?:house|game|show)\b", I)),
        ("nominated", re.compile(pre + n + appos + r"\s+" + be.replace("is|", "is|") + r"\s+" + adv + r"(?:nominated|put\s+(?:up|on\s+the\s+block))(?!\s+(?:for|to|as)\s+(?!eviction\b))(?!\s+of\b)", I)),
        ("nominated", re.compile(pre + n + r"\s+is\s+on\s+the\s+block(?!\s+of\b)", I)),
        ("nominated", re.compile(r"\b(?:nominated|nominates|put|puts|placed|places)\s+" + n + r"\s+(?:up\b|on\s+the\s+block|for\s+eviction)", I)),
        ("nominated", re.compile(r"\b(?:nominated|on\s+the\s+block)\s+(?:beside|alongside|next\s+to|opposite|against)\s+" + n, I)),
        ("nominated", re.compile(r"\breplaced\s+(?:on\s+the\s+block\s+)?by\s+" + n, I)),
        ("removed", re.compile(pre + n + r"\s+(?:was|is|has\s+been)\s+(?:replaced\s+on\s+the\s+block|(?:taken|removed|pulled)\s+(?:off|from)\s+the\s+block)", I)),
        ("removed", re.compile(r"\b(?:took|takes|taking|removed|removes|pulled|pulls)\s+" + n + r"\s+(?:off|from)\s+the\s+block", I)),
        ("hoh", re.compile(pre + n + r"\s+(?:won|wins|has\s+won|had\s+won|is\s+the\s+new|is\s+now\s+the|becomes|became|has\s+become)\s+(?:the\s+)?(?:new\s+)?(?:first\s+|latest\s+)?" + hoh_w, I)),
        ("hoh", re.compile(pre + n + r"\s+is\s+(?:the\s+)?(?:new\s+)?" + hoh_w, I)),
        ("hoh", re.compile(r"(?:the\s+)?(?:new\s+)?" + hoh_w + r"\s+is\s+(?:now\s+)?" + n, I)),
        ("hoh", re.compile(pre + n + r"\s+(?:holds|holding|keeps|kept|has)\s+(?:the\s+)?" + hoh_w, I)),
        ("veto", re.compile(pre + n + r"\s+(?:won|wins|has\s+won|had\s+won)\s+(?:the\s+)?(?:power\s+of\s+)?veto\b", I)),
        ("veto", re.compile(pre + n + r"\s+(?:holds|holding|keeps|kept|has)\s+(?:the\s+)?(?:power\s+of\s+)?veto\b", I)),
        ("veto", re.compile(pre + n + r"\s+(?:takes|took|taking)\s+(?:the\s+)?(?:power\s+of\s+)?veto\s+home\b", I)),
    ]


# a role named instead of a person: "The Head of Household was voted out" is a claim about whoever the board says holds the role
_ROLE_EVICTED = [
    ("hohName", "the Head of Household", re.compile(r"\bthe\s+(?:head\s+of\s+household|hoh)\s+(?:was|is|has\s+been|got)\s+(?:\w+ly\s+)?(?:voted\s+out|evicted)", re.IGNORECASE)),
    ("vetoHolderName", "the veto holder", re.compile(r"\bthe\s+(?:power\s+of\s+)?veto\s+(?:holder|winner)\s+(?:was|is|has\s+been|got)\s+(?:\w+ly\s+)?(?:voted\s+out|evicted)", re.IGNORECASE)),
]


def _clause_of(sent: str, start: int, end: int) -> str:
    """The claim's OWN clause: from the previous clause break (, ; : dash, or 'but/and/while/though') to the next one. Exclusions are scoped to it, not to the whole sentence."""
    breaks = [m for m in re.finditer(r"[,;:—–]|\s-\s|\b(?:but|and|while|though|although|because|so)\b", sent, re.IGNORECASE)]
    lo = max([b.end() for b in breaks if b.end() <= start], default=0)
    hi = min([b.start() for b in breaks if b.start() >= end], default=len(sent))
    return sent[lo:hi]


def _is_assertion(sent: str, m: "re.Match[str]", masked: Optional[str] = None) -> bool:
    """`masked` is `sent` with every roster name blanked to same-length filler: a name such as "Will" or "Hope" must not read as the modal verb or the feeling."""
    full = sent
    if masked is not None and len(masked) == len(sent):
        sent = masked
    clause = _clause_of(sent, m.start(), m.end())
    if "?" in sent:
        return False
    if _FICTION.search(clause) or _WHOLE_SENTENCE.search(sent):
        return False
    upto = sent[max(0, sent.find(clause)):m.end()]  # negation, a condition or another week count BEFORE the result verb ends; "evicted with no votes" / "evicted before anyone could say goodbye" are still a result
    if _NEG.search(upto) or _MODAL.search(upto) or _PAST_WEEK.search(upto):
        return False
    # a report or a rumour before the claim ("Bo says Ana has been voted out") is somebody's claim, not the narrator's
    before = sent[:m.start()]
    if _REPORT.search(before):
        return False
    # a leading "if/when/after/once" on the whole sentence also makes the claim a condition, even across a comma ("If Ana is voted out, ...")
    if "," not in sent[:m.start()] and re.match(r"\s*(?:if|when|once|after|before|unless|suppose|imagine|whenever|should|what\s+if)\b", sent, re.IGNORECASE):
        return False
    return True


_PRONOUN_LEAD = re.compile(r"^\s*(?:she|he|they)\b", re.IGNORECASE)


def _alias_map(names) -> dict:
    """full name -> the ways a narrator may name them: the full name, plus the first or last name alone when it is unique across the roster (and at least 3 letters)."""
    firsts, lasts = {}, {}
    for n in names:
        parts = n.split()
        if len(parts) > 1:
            firsts.setdefault(parts[0], []).append(n)
            lasts.setdefault(parts[-1], []).append(n)
    out = {n: [n] for n in names}
    for tbl in (firsts, lasts):
        for w, owners in tbl.items():
            if len(owners) == 1 and len(w) >= 3 and w not in names:
                out[owners[0]].append(w)
    return out


def _resolve_pronouns(sent: str, prev: str, names) -> str:
    """A clause that opens with a pronoun ("She has been evicted.", "...; she was voted out") names the ONE rostered person of the text before it, when there is exactly one."""
    parts = re.split(r"(;)", sent)
    last = prev
    out = []
    for part in parts:
        if _PRONOUN_LEAD.match(part):
            named = [n for n in names if re.search(r"(?<![\w'’])" + re.escape(n) + r"(?![\w'’])", last)]
            if len(named) == 1:
                part = _PRONOUN_LEAD.sub(" " + named[0], part, count=1)
        if part.strip() and part != ";":
            last = part
        out.append(part)
    return "".join(out)


def roster_claims(text: str, roster: "list[str]", live: Optional[dict] = None) -> "list[RosterClaim]":
    """Every closed-form claim about a rostered houseguest the narrator ASSERTS in `text` (outside quotes), whether or not the board holds it. One sentence may hold several claims. With `live`, a role named
    instead of a person ("The Head of Household was voted out") is a claim about whoever the board says holds the role."""
    out: "list[RosterClaim]" = []
    nar = narration_only(text or "")
    names = [str(n).strip() for n in roster if n and str(n).strip()]
    amap = _alias_map(names)
    forms = {n: _forms(al) for n, al in amap.items()}
    prev = ""
    for sm in _SENT.finditer(nar):
        raw = sm.group(0)
        if not raw.strip():
            continue
        sent = _resolve_pronouns(raw, prev, names)
        prev = raw
        lead = len(raw) - len(raw.lstrip())
        span = (sm.start() + lead, sm.start() + len(raw.rstrip()))
        shown = text[span[0]:span[1]]
        seen = set()
        masked = sent
        for al in sorted({a for v in amap.values() for a in v}, key=len, reverse=True):
            masked = re.sub(r"(?<![\w'’])" + re.escape(al) + r"(?![\w'’])", lambda mm: "N" * len(mm.group(0)), masked)
        for name in names:
            for kind, rx in forms[name]:
                m = rx.search(sent)
                if m and (kind, name) not in seen and _is_assertion(sent, m, masked):
                    seen.add((kind, name))
                    out.append(RosterClaim(shown, span, kind, name))
        if isinstance(live, dict):
            for key, label, rx in _ROLE_EVICTED:
                m = rx.search(sent)
                if m and _is_assertion(sent, m, masked):
                    out.append(RosterClaim(shown, span, "evicted", str(live.get(key) or label)))
    return out


def board_holds(kind: str, name: str, live: dict) -> Optional[bool]:
    """Does the engine's board hold this claim? True / False, or None when the board cannot say (unreadable): then nothing is judged."""
    if not isinstance(live, dict):
        return None
    low = name.lower()

    def _in(key):
        v = live.get(key)
        return None if v is None else any(str(x).lower() == low for x in v)
    if kind == "evicted":
        return _in("evictedNames")
    if kind == "nominated":
        return _in("nomNames")
    if kind == "removed":
        v = live.get("nomNames")
        return None if v is None else not any(str(x).lower() == low for x in v)  # "taken off the block" holds when they are not on it
    if kind == "hoh":
        h = live.get("hohName")
        return None if "hohName" not in live else (bool(h) and str(h).lower() == low)
    if kind == "veto":
        v = live.get("vetoHolderName")
        return None if "vetoHolderName" not in live else (bool(v) and str(v).lower() == low)
    return None


def roster_of(live: dict) -> "list[str]":
    if not isinstance(live, dict):
        return []
    names = [live.get("hohName"), live.get("vetoHolderName"), live.get("playerName")] + list(live.get("nomNames") or []) + list(live.get("activeNames") or []) + list(live.get("evictedNames") or [])
    return [n for n in dict.fromkeys(n for n in names if n)]


def contradictions(text: str, live: dict) -> "list[RosterClaim]":
    """The roster claims the engine's board DENIES (the finding the breaker reports)."""
    return [c for c in roster_claims(text, roster_of(live), live) if board_holds(c.kind, c.name, live) is False]

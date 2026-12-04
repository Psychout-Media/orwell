"""ORW-1382: the scene breaker's predicate rebuilt on the engine's ROSTER and a CLOSED set of claim forms (not on word lists around the words).

A claim here is: a houseguest NAMED from the engine's roster + a closed result verb in one of a few fixed forms ("<name> was voted out", "the house voted <name> out", "<name> won HOH",
"<name> was nominated", "<name> won the veto"), asserted in the NARRATOR's voice (outside any quotation), as a plain present, past or perfect statement. It is a contradiction when the
engine's board does not hold it (the named person is not on the evicted list, is not a nominee, is not the HOH, does not hold the veto). Everything else, a negation ("nobody has been voted
out yet"), a condition, a question, a plan or fear, a memory of another week, a report of what someone said, is NOT a claim: it is never a finding. No form is a pattern that removes text; this
module only DESCRIBES claims. Pure: no read, no ledger, no cut. Invented names in tests; roles only in the engine."""
from __future__ import annotations

import re
from typing import NamedTuple, Optional

KIND_FACT_KEY = {"evicted": "evicted", "nominated": "nominees", "hoh": "hoh", "veto": "veto_decision"}


class RosterClaim(NamedTuple):
    sentence: str
    span: "tuple[int, int]"
    kind: str  # evicted | nominated | hoh | veto
    name: str


# The narrator's own voice: every quoted span (straight or curly double quotes) is blanked to spaces (same length), a quote left open blanks to the end.
def narration_only(text: str) -> str:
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
_SENT = re.compile(r"(?:[^.!?\n]|[.!?]+(?=\s*[a-z]))+[.!?]*|\n")  # a "!" or "?" followed by a lowercase word is an attribution ("Cy Moss wins HOH! he jokes, mimicking the host"), not a sentence end


def _forms(name: str):
    n = re.escape(name)
    appos = r"(?:,[^,.;:!?\n]{1,40},)?"  # an appositive: "Ana Reed, quiet as ever, was voted out"
    pre = r"(?<![\w'’])"
    post = r"(?![\w'’])"
    # the object of the verb must be the GAME ("voted out of the house", "evicted from the game"): "voted out of a card game" or "evicted from the kitchen" is not a result of the vote
    # the claim must END where a result ends: "voted out of the house." / "...house and never looked back" / "...house, ..."; "game of cards", "house band", "house of cards", "as the cook" do not
    end = r"(?=\s*(?:[.,;:!?\u2014\u2013]|$|\s(?:and|but|by|with|tonight|today|then|that|after|before|while|so|yet|last|never|without)\b))"
    tail = r"(?!\s+(?:of|from)\s+(?!the\s+(?:big\s+brother\s+)?(?:house|game|show)\b" + end + r"))(?!\s+(?:as|into|for|to)\b)"
    evict_verb = r"(?:voted\s+out|evicted)" + tail
    anyend = r"(?!\s+(?:on|at|in|for|as|over|during|from)\b)"
    house = r"(?:the\s+house|the\s+houseguests|everyone|everybody|the\s+others|they|the\s+vote|america|the\s+jury)"
    return [
        ("evicted", re.compile(pre + n + post + appos + r"\s+(?:was|is|has\s+(?:just\s+)?been|had\s+been|got|gets)\s+(?:(?:\w+ly|just|now|also)\s+)*" + evict_verb, re.IGNORECASE)),
        ("evicted", re.compile(pre + house + r"\s+(?:has\s+|have\s+|had\s+)?(?:(?:already|just|finally)\s+)?(?:voted\s+|evicted\s+)" + pre + n + post + r"(?:\s+out)?" + tail, re.IGNORECASE)),
        ("evicted", re.compile(pre + house + r"\s+(?:has\s+|have\s+|had\s+)?voted\s+out\s+" + pre + n + post, re.IGNORECASE)),
        ("nominated", re.compile(pre + n + post + appos + r"\s+(?:was|is|has\s+(?:just\s+)?been|had\s+been|got)\s+(?:(?:\w+ly|just|now|also)\s+)*(?:nominated|put\s+(?:up|on\s+the\s+block))(?!\s+(?:for|to|as)\s+(?!eviction\b))(?!\s+of\b)", re.IGNORECASE)),
        ("nominated", re.compile(pre + n + post + r"\s+is\s+on\s+the\s+block(?!\s+of\b)", re.IGNORECASE)),
        ("hoh", re.compile(pre + n + post + r"\s+(?:won|wins|has\s+won|had\s+won|is\s+the\s+new|is\s+now\s+the|becomes|became|has\s+become)\s+(?:the\s+)?(?:new\s+)?(?:head\s+of\s+household|hoh)\b" + anyend, re.IGNORECASE)),
        ("hoh", re.compile(pre + n + post + r"\s+is\s+(?:the\s+)?(?:new\s+)?(?:head\s+of\s+household|hoh)\b" + anyend, re.IGNORECASE)),
        ("hoh", re.compile(r"(?:the\s+)?(?:new\s+)?(?:head\s+of\s+household|hoh)\s+is\s+(?:now\s+)?" + pre + n + post, re.IGNORECASE)),
        ("veto", re.compile(pre + n + post + r"\s+(?:won|wins|has\s+won|had\s+won)\s+(?:the\s+)?(?:power\s+of\s+)?veto\b" + anyend, re.IGNORECASE)),
    ]


def _clause_of(sent: str, start: int, end: int) -> str:
    """The claim's OWN clause: from the previous clause break (, ; : dash, or 'but/and/while/though') to the next one. Exclusions are scoped to it, not to the whole sentence."""
    breaks = [m for m in re.finditer(r"[,;:—–]|\s-\s|\b(?:but|and|while|though|although|because|so)\b", sent, re.IGNORECASE)]
    lo = max([b.end() for b in breaks if b.end() <= start], default=0)
    hi = min([b.start() for b in breaks if b.start() >= end], default=len(sent))
    return sent[lo:hi]


def _is_assertion(sent: str, m: "re.Match[str]") -> bool:
    clause = _clause_of(sent, m.start(), m.end())
    if "?" in sent:
        return False
    if _FICTION.search(clause):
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


def roster_claims(text: str, roster: "list[str]") -> "list[RosterClaim]":
    """Every closed-form claim about a rostered houseguest the narrator ASSERTS in `text` (outside quotes), whether or not the board holds it."""
    out: "list[RosterClaim]" = []
    nar = narration_only(text or "")
    names = [str(n).strip() for n in roster if n and str(n).strip()]
    prev = ""
    for sm in _SENT.finditer(nar):
        sent = sm.group(0)
        if not sent.strip():
            continue
        if _PRONOUN_LEAD.match(sent):  # "Ana Reed hugs everyone at the door. She has been evicted.": the pronoun is the one rostered name of the sentence before
            named = [n for n in names if re.search(r"(?<![\w'’])" + re.escape(n) + r"(?![\w'’])", prev)]
            if len(named) == 1:
                sent = _PRONOUN_LEAD.sub(" " + named[0], sent, count=1)
        prev = sm.group(0) if sm.group(0).strip() else prev
        for name in names:
            for kind, rx in _forms(name):
                m = rx.search(sent)
                if m and _is_assertion(sent, m):
                    lead = len(sent) - len(sent.lstrip())
                    out.append(RosterClaim(text[sm.start() + lead:sm.start() + len(sent.rstrip())], (sm.start() + lead, sm.start() + len(sent.rstrip())), kind, name))
                    break
            else:
                continue
            break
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
    return [c for c in roster_claims(text, roster_of(live)) if board_holds(c.kind, c.name, live) is False]

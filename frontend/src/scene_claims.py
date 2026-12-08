"""ORW-1382: the scene breaker's predicate rebuilt on the engine's ROSTER and a CLOSED set of claim forms (not on word lists around the words).

A claim here is: a houseguest NAMED from the engine's roster + a closed result verb in one of a few fixed forms ("<name> was voted out", "the house voted <name> out", "<name> won HOH",
"<name> was nominated", "<name> won the veto"), asserted in the NARRATOR's voice (outside any quotation), as a plain present, past or perfect statement. It is a contradiction when the
engine's board does not hold it (the named person is not on the evicted list, is not a nominee, is not the HOH, does not hold the veto). Everything else, a negation ("nobody has been voted
out yet"), a condition, a question, a plan or fear, a memory of another week, a report of what someone said, is NOT a claim: it is never a finding. No form is a pattern that removes text; this
module only DESCRIBES claims. Pure: no read, no ledger, no cut. Invented names in tests; roles only in the engine."""
from __future__ import annotations

import functools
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
    return _forms_cached(tuple(sorted(set(aliases))))


@functools.lru_cache(maxsize=512)  # one roster's patterns compile once, not on every narration (the re module's own cache is too small for 30 names x 18 forms)
def _forms_cached(aliases):
    n = _name_re(aliases)
    appos = r"(?:,[^,.;:!?\n]{1,40},)?"  # an appositive: "Ana Reed, quiet as ever, was voted out"
    pre = r"(?<![\w'’])"
    # the object of the verb must be the GAME ("voted out of the house", "evicted from the game"): "voted out of a card game" or "evicted from the kitchen" is not a result of the vote
    # the claim must END where a result ends: "...house." / "...house and never looked back" / "...house in the opening hour"; "game of cards", "house band", "house of cards", "as the cook" do not
    end = (r"(?=\s*(?:[.,;:!?\u2014\u2013]|$|\s(?:and|but|by|with|tonight|today|then|that|after|before|while|so|yet|last|never|without|in|on|at|during|within|an|a|this|yesterday|earlier|just|\w+ly)\b|\s\d))")
    tail = r"(?!\s+(?:of|from)\s+(?!the\s+(?:big\s+brother\s+)?(?:house|game|show)\b" + end + r"))(?!\s+(?:as|into|for|to)\b)"
    evict_verb = r"(?:voted\s+out|evicted)" + tail
    house = r"(?:the\s+house|the\s+houseguests|everyone|everybody|the\s+others|they|the\s+vote|america|the\s+jury)"
    be = r"(?:was|is|has\s+(?:just\s+)?been|had\s+been|got|gets)"
    adv = r"(?:(?:\w+ly|just|now|also)\s+)*"
    hoh_w = r"(?:head\s+of\s+household|hoh)\b(?!-)"
    I = re.IGNORECASE
    # ORW-1384, "the house voted <name> out": the word AFTER the name is the result. "voted <name>" alone is any other vote ("voted Ana the best cook"), so "out" or "off" is required, and
    # what follows it must still be the game ("out of the kitchen", "off the couch" are not). "for good" / "as the first evictee" / "to the jury" still are.
    past = r"(?:has\s+|have\s+|had\s+)?(?:(?:already|just|finally)\s+)?"
    second = r"(?:\s+and\s+(?-i:[A-Z])[\w'’-]*(?:\s+(?-i:[A-Z])[\w'’-]*)?)?"  # "voted <name> and <name> out"
    out_tail = (r"(?!\s+(?:of|from)\s+(?!the\s+(?:big\s+brother\s+)?(?:house|game|show)\b" + end + r"))"
                r"(?!\s+(?:as(?!\s+the\s+\w+\s+(?:evictee|houseguest)\b)|into|for(?!\s+good\b)|to(?!\s+the\s+jury\b))\b)")
    off_end = r"(?=\s*(?:[.,;:!?—–]|$)|\s+the\s+(?:big\s+brother\s+)?(?:house|game|show)\b)"
    not_owner = r"(?!(?:\s+(?-i:[A-Z])[\w-]*)?['’]s\b)"  # "<First> <Last>'s pizza" is the pizza, also when only the first name matched
    whole = r"(?=(" + n + r"))\1"  # the longest way of naming them, never given back: a refused ending after the full name is not retried after the first name alone
    return [
        ("evicted", re.compile(pre + n + appos + r"\s+" + be + r"\s+" + adv + evict_verb, I)),
        ("evicted", re.compile(pre + house + r"\s+" + past + r"voted\s+" + n + second + r"\s+(?:out\b" + out_tail + r"|off\b" + off_end + r")", I)),
        ("evicted", re.compile(pre + house + r"\s+" + past + r"evicted\s+" + whole + not_owner + tail, I)),
        ("evicted", re.compile(pre + house + r"\s+" + past + r"voted\s+out\s+" + whole + not_owner + out_tail, I)),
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


# ORW-1382 (ships on, so a false report rewrites a real reply): a sentence that looks back at another week, asks, or voices a guess or a hope is left alone.
_LOOKS_BACK = re.compile(r"\b(?:last\s+week(?:['’]s)?|(?:in|during|from)\s+week\s+\w+|weeks?\s+ago|the\s+week\s+before|back\s+then|previously|earlier\s+this\s+(?:season|game))\b", re.IGNORECASE)
_GUESS = re.compile(r"\b(?:i\s+(?:think|bet|guess|reckon|feel)|my\s+(?:money|bet|guess)|maybe|perhaps|probably|surely)\b|\?", re.IGNORECASE)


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
    if _FICTION.search(clause) or _WHOLE_SENTENCE.search(sent) or _PLAYING_HOST.search(sent):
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


# ── ORW-1382 frames: the narrator's own ways of stating the board, measured on real narration ──────────────────────────────────────────────────────────────
# The closed forms above are textbook phrasings ("X won HOH", "X was voted out"); the live narrator rarely writes them. On 68 sentences of real narration (the
# 2026-06-23 live run) they caught 2 of 54 claims, and the sealed held-out set 2 gave 3 of 18. The narrator states the board through the props and the
# seats of the game: "sits in the HOH chair", "the golden veto medallion around her neck", "still on the block", "on the nomination couch", "stands before
# the nomination wheel", "Name, the new HOH". A FRAME is a rostered name as the subject of a clause whose predicate holds one of those cues, or a name as
# the object of a nominating act. The same exclusions as the closed forms apply (quotes, questions, negation, conditions, another week, a report or
# fiction), plus a FORMER role ("former HOH", "outgoing HOH", "nearly won HOH", "HOH contender"). Precision first: a cue needs the prop or the seat, never
# the bare word ("veto comp", "veto winner" as a career line, "the HOH competition" are not claims).
_HOH_W = r"(?:head\s+of\s+household|hoh)"
# How a cue is tied to the name before it. "tight": only a closed run of linking words may sit between them, so "Ana glances at the two on the block" and "Ana corners the HOH" are not claims about Ana.
# "worn": a prop on the person (or a title adverbial such as "as HOH"), tied to the clause's subject across a longer predicate, unless that predicate only LOOKS at or reaches for it.
_CUES = [
    ("tight", "hoh", re.compile(r"\b(?:sits?|sitting|seated|perched|lounging|sprawled|curled(?:\s+up)?)\s+in\s+the\s+" + _HOH_W + r"\s+chair\b", re.I)),
    ("worn", "hoh", re.compile(r"\b(?:wearing|wears)\s+(?:the|her|his|their)\s+" + _HOH_W + r"\s+key\b|\b(?:holds|holding|clutching|clutches|with)\s+(?:her|his|their)\s+" + _HOH_W + r"\s+key\b", re.I)),
    ("tight", "hoh", re.compile(r"\bis\s+(?:the\s+)?(?:new\s+)?" + _HOH_W + r"\b(?!-|\s+(?:comp\w*|competition|race|battle|contest|contender|hopeful|challenge|ceremony|chair|room|suite|bed|key|reign|title|endurance|door))", re.I)),
    ("tight", "hoh", re.compile(r"(?<=[,\u2014\u2013])\s*the\s+(?:new\s+|accidental\s+)?" + _HOH_W + r"\b(?=\s*(?:[,.;:!\u2014\u2013]|$|\s+who\b))", re.I)),
    ("worn", "hoh", re.compile(r"\bas\s+(?:the\s+new\s+)?" + _HOH_W + r"\b(?=\s*(?:[,.;:!\u2014\u2013]|$|\s+(?:and|who)\b))", re.I)),
    ("tight", "hoh", re.compile(r"^(?:\s+(?-i:[A-Z])[\w-]+)?['\u2019]s\s+(?:new\s+)?" + _HOH_W + r"\s+(?:reign|week|room|suite|title|win|key)\b", re.I)),
    ("worn", "hoh", re.compile(r"\b(?:riding|basking\s+in|enjoying|fresh\s+off)\b[^.;:]{0,25}?\b(?:her|his|their)\s+(?:new\s+)?" + _HOH_W + r"\s+(?:win|reign)\b", re.I)),
    ("tight", "hoh", re.compile(r"\b(?:stands?|standing|steps?\s+up|stepping\s+up)\s+(?:before|in\s+front\s+of|at|to)\s+the\s+nomination\s+wheel\b", re.I)),
    ("tight", "hoh", re.compile(r"\b(?:rose|rises|rising|stood|stands)\s+from\s+the\s+" + _HOH_W + r"\s+chair\b", re.I)),
    ("worn", "veto", re.compile(r"\b(?:wearing|wears)\s+(?:the\s+|her\s+|his\s+|their\s+)?(?:golden\s+)?(?:(?:veto|pov)\s+)?(?:medallion|necklace|pendant)\b|"
                                r"\b(?:(?:veto|pov)\s+(?:medallion|necklace|pendant)|golden\s+medallion)(?:\s+(?:still\s+)?(?:swinging|glinting|hanging|gleaming|resting))?\s+(?:around|from|on|at|against)\s+(?:her|his|their)\s+(?:neck|chest)\b|"
                                r"\bwith\s+the\s+golden\s+(?:(?:veto|pov)\s+)?medallion(?=[,.;:!]|\s+aroun|$)", re.I)),
    ("tight", "veto", re.compile(r"\bthe\s+power\s+of\s+veto\s+is\s+(?:hers|his|theirs)\b", re.I)),
    ("tight", "nominated", re.compile(r"\b(?:still\s+|now\s+|right\s+back\s+|back\s+)?on\s+the\s+(?:block|nomination\s+(?:couch|chairs?|seats?|bench))\b(?!\s+(?:of|for)\b)", re.I)),
    ("tight", "nominated", re.compile(r"\b(?:rises|rose|rising|sits|sat|sitting)\s+(?:from|in|on)\s+the\s+(?:eviction|nomination|nominee['\u2019]?s?)\s+(?:chair|seat|couch)\b", re.I)),
    ("tight", "evicted", re.compile(r"\b(?:has|have|had)\s+(?:just\s+)?been\s+(?:officially\s+)?evicted\b(?!\s+(?:from|out\s+of)\s+(?!the\s+(?:big\s+brother\s+)?(?:house|game|show)\b))", re.I)),
]
# the linking run a "tight" cue allows after the name (after any appositive set off by a pair of dashes or commas)
_LINK = re.compile(r"(?:[\s,\u2014\u2013]|\b(?:is|are|was|were|has|have|had|you|she|he|they|and|both|still|now|already|just|officially|finally|currently|right|back|again|side\s+by\s+side|together|"
                   r"sits?|sitting|seated|sat|stands?|standing|stood|remains?|stays?|waits?|waiting)\b)*", re.I)
_APPOSITIVE = re.compile(r"^\s*(?:[\u2014\u2013][^\u2014\u2013]*[\u2014\u2013]|,[^,\u2014\u2013]*,)")
_ONLY_LOOKS = re.compile(r"\b(?:eye(?:s|d|ing)?|star(?:es?|ed|ing)|look(?:s|ed|ing)?|glanc\w*|glar\w*|watch\w*|stud(?:y|ies|ied|ying)|point\w*|reach\w*|touch\w*|admir\w*|notic\w*|sees?|saw|nods?|gestur\w*)\b", re.I)


def _tied(attach: str, gap: str) -> bool:
    if attach == "worn":
        return not _ONLY_LOOKS.search(gap)
    while True:
        if _LINK.fullmatch(gap):
            return True
        m = _APPOSITIVE.match(gap)
        if not m:
            return False
        gap = gap[m.end():]


# a houseguest doing the host ("does his best host voice — Ana Reed, you have been evicted —", "plays host for the camera") is a performance, not the narrator's statement
_PLAYING_HOST = re.compile(r"\b(?:host\s+voice|plays?\s+(?:the\s+)?host|playing\s+(?:the\s+)?host|impression\s+of|impersonat\w*|does\s+(?:his|her|their)\s+best)\b", re.I)
_LEAD_COND = re.compile(r"\s*(?:if|when|once|after|before|unless|suppose|imagine|whenever|should|what\s+if)\b", re.I)
_FORMER = re.compile(r"\b(?:former|outgoing|ex-|nearly|almost|wannabe|would-be|contender|hopeful|previous|last\s+week['’]?s?)\b", re.I)
_CLAUSE_END = re.compile(r"[;:]|\.(?=\s)|$")
_PAST_WEEK_F = re.compile(r"\b(?:last\s+(?:week|season|year|time)|earlier\s+(?:this\s+)?(?:week|season|game)|previously|used\s+to|in\s+week\s+\w+|weeks?\s+ago|the\s+week\s+before|back\s+then)\b", re.IGNORECASE)
_OBJ_LEAD = re.compile(r"\b(?:against|to|with|for|by|of|from|at|beside|alongside|over|than|about|like)\s+$", re.IGNORECASE)


def _subject_names(sent: str, start: int, rx_any) -> "list[tuple[int, int, str]]":
    """The names that open a subject run at `start`: "A", "A and B", "A, B and C" (each as (start, end, alias))."""
    out = []
    pos = start
    while True:
        m = rx_any.match(sent, pos)
        if not m:
            break
        out.append((m.start(), m.end(), m.group(0)))
        j = re.match(r"(?:\s*,\s*|\s+and\s+|\s*,\s*and\s+)", sent[m.end():])
        if not j:
            break
        pos = m.end() + j.end()
    return out


@functools.lru_cache(maxsize=64)
def _any_name(aliases):
    return re.compile(r"(?<![\w'’])(?-i:(?:" + "|".join(re.escape(a) for a in aliases) + r"))(?![\w'’])")


def _frame_claims(sent: str, masked: str, amap: dict) -> "set[tuple[str, str]]":
    """(kind, full name) for every frame in one narrator sentence (quotes already blanked, pronouns resolved)."""
    found: "set[tuple[str, str]]" = set()
    if "?" in sent or _FICTION.search(sent) or _WHOLE_SENTENCE.search(sent) or _PLAYING_HOST.search(sent):
        return found
    owner = {a: n for n, al in amap.items() for a in al}
    aliases = sorted(owner, key=len, reverse=True)
    if not aliases:
        return found
    any_name = _any_name(tuple(aliases))
    used = set()
    for m in any_name.finditer(sent):
        if m.start() in used:
            continue
        subj = _subject_names(sent, m.start(), any_name)
        for a in subj:
            used.add(a[0])
        tail_from = subj[-1][1]
        end = _CLAUSE_END.search(sent, tail_from)
        window = sent[tail_from:end.start() if end else len(sent)][:160]
        mwin = masked[tail_from:tail_from + len(window)] if len(masked) == len(sent) else window
        nxt = any_name.search(sent, tail_from)
        if nxt and nxt.start() - tail_from < len(window):
            cut = nxt.start() - tail_from
            window, mwin = window[:cut], mwin[:cut]   # another person starts their own clause: the cue after them is theirs
        before = sent[:m.start()]
        if _REPORT.search(before) or _OBJ_LEAD.search(before):
            continue
        if "," not in before and _LEAD_COND.match(sent):
            continue
        for attach, kind, rx in _CUES:
            c = rx.search(window)
            if not c or not _tied(attach, window[:c.start()]):
                continue
            lo = max([b.end() for b in re.finditer(r"[,;:—–]", masked[:m.start()])], default=0) if len(masked) == len(sent) else 0
            lead = (masked if len(masked) == len(sent) else sent)[lo:m.start()]
            upto = lead + " " + mwin[:c.end()]
            cue_text = window[max(0, c.start() - 12):c.end() + 12]
            if _NEG.search(upto) or _MODAL.search(upto) or _PAST_WEEK_F.search(upto) or _FORMER.search(upto) or _FORMER.search(cue_text) or _PAST_WEEK_F.search(window[c.end():c.end() + 30]):
                continue
            for a in subj:
                found.add((kind, owner[a[2]]))
    # the object of a nominating act: "put A and B on the block", "put up A and B", "named her replacement: A", "beside A on the block"
    for rx in (re.compile(r"\b(?:put|puts|putting|placed|places)\s+(?:up\s+)?(?=[A-Z])", re.I),
               re.compile(r"\bnamed\s+(?:her|his|their|the)\s+replacement(?:\s+nominee)?\s*[:,—–-]?\s*", re.I),
               re.compile(r"\b(?:beside|alongside|next\s+to)\s+(?=(?-i:[A-Z])[\w'’-]*(?:\s+(?-i:[A-Z])[\w'’-]*)?\s+on\s+the\s+block\b)", re.I)):
        for c in rx.finditer(sent):
            upto = masked[:c.start()] if len(masked) == len(sent) else sent[:c.start()]
            if _NEG.search(upto[-60:]) or _MODAL.search(upto[-60:]):
                continue
            subj = _subject_names(sent, c.end(), any_name)
            if not subj:
                continue
            rest = sent[subj[-1][1]:subj[-1][1] + 40]
            if rx.pattern.startswith(r"\b(?:put") and not re.match(r"\s+on\s+the\s+block\b|\s+for\s+eviction\b|[\s,:.;—–-]|$", rest):
                continue
            if rx.pattern.startswith(r"\b(?:put") and "up" not in sent[c.start():c.end()].lower() and not re.match(r"\s+on\s+the\s+block\b|\s+for\s+eviction\b", rest):
                continue
            if _PAST_WEEK.search(sent[c.start():subj[-1][1] + 40]):
                continue
            for a in subj:
                found.add(("nominated", owner[a[2]]))
    # a title before the name: "the new HOH, Sierra Hughes", "...that now belongs to Alondra Eaton" (the nomination wheel / the key / the veto)
    for c in re.finditer(r"\bthe\s+new\s+" + _HOH_W + r"\s*,\s*", sent, re.I):
        subj = _subject_names(sent, c.end(), any_name)
        for a in subj:
            found.add(("hoh", owner[a[2]]))
    for c in re.finditer(r"\b(?:nomination\s+wheel|" + _HOH_W + r"\s+key)\b[^.;:]{0,80}?\b(?:now\s+)?belongs\s+to\s+", sent, re.I):
        for a in _subject_names(sent, c.end(), any_name):
            found.add(("hoh", owner[a[2]]))
    return found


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
        if _GUESS.search(sent):
            continue
        # only the part that looks back is dropped: "She's put Ana and Bo on the block: Bo, who won veto last week." still states this week's block
        sent = re.sub(r"[^:;]+", lambda mm: " " * len(mm.group(0)) if _LOOKS_BACK.search(mm.group(0)) else mm.group(0), sent)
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
        for kind, name in sorted(_frame_claims(sent, masked, amap)):   # ORW-1382 frames (the narrator's props and seats)
            if (kind, name) not in seen:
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

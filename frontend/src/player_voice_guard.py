"""ORW-725 - the player-voice net: narration never speaks for the player, and never hands the player's own words to a houseguest.

The player is plugged in: what they say, do and decide is only what they typed this turn. A playtest showed two model failures the prompt rule alone cannot close:
  A  the narrator writes the player in the FIRST person (an action, then a quoted answer the player never typed), or narrates a decision the player never made;
  B  a houseguest's quoted line is the player's own message, recited back as that houseguest's speech.

This module is a narrow, pure, fail-open DETECTOR over the sentence-buffered chunks the stream already emits (the same shape as the knowledge/presence wall guards): it WITHHOLDS a whole offending sentence
before it is shown and never authors, rewrites or substitutes text. It cannot judge intent: it catches the shapes below only, and anything else streams as before.

  player-speech   `You say, \"...\"` where the quote is not in the player's own message
  first-person    an unquoted sentence that starts "I <physical action verb>" (a narrator-as-host never does these), plus the unattributed quoted line that follows it
  decision        "you decide / agree / accept / choose / vote / promise / resolve" (outside quotes, not hedged, not a question) when the player's own message holds no such verb
  recitation      a labelled houseguest quote that opens with, or contains, a run of the player's own message words (a houseguest QUESTION that repeats >= 8 opening words, or >= 10 words in a row, of a question the player typed; statements and deal terms are never judged)

Off by `ORWELL_PLAYER_VOICE_GUARD=0`; default on. Pure, no rng, no I/O.
"""
from __future__ import annotations

import functools
import os
import re
from typing import Any, List, Optional, Tuple

from src.predisplay_check import _HEDGE_RE, _parts, _scan_quotes  # reuse the checker's lossless sentence split and quote scan

FACT_FIRST_PERSON = "first-person"
FACT_SPEECH = "player-speech"
FACT_DECISION = "decision"
FACT_RECITATION = "recitation"

_OPEN_RUN = 8    # a houseguest question OPENING with this many of the player's own question words in a row
_CROSS_RUN = 10  # or this many in a row across sentences of the same speech


def enabled() -> bool:
    return os.environ.get("ORWELL_PLAYER_VOICE_GUARD", "1").strip().lower() not in ("0", "false", "off", "no")


# "I" + a physical or narrated action: narration in the player's first person. A casting producer's speech is quoted-free first person too, so the caller only runs this in a started game.
_FP_ACT = (r"(?:lean(?:ed)?|settle[sd]?|pour(?:ed)?|nod(?:ded)?|shrug(?:ged)?|glance[sd]?|lift(?:ed)?|tip(?:ped)?|fold(?:ed)?|slide|slid|"
           r"set\s+(?:my|the|down)|push(?:ed)?\s+(?:back|away|off|through)|cross(?:ed)?\s+(?:to|the|over)|step(?:ped)?\s+(?:out|back|in|over|aside|forward)|"
           r"turn(?:ed)?\s+(?:to|toward|back|away)|sit\s+(?:down|back|on|beside|by)|sat\s+(?:down|back|on|beside|by)|stand\s+up|stood\s+up|reach(?:ed)?\s+(?:for|out|across)|"
           r"let\s+(?:the|my|a)|gave?\s+[A-Z]|excuse[sd]?\s+myself|head(?:ed)?\s+(?:to|for|into|over)|walk(?:ed)?\s+(?:to|over|across|into|through|out|back)|shake\s+(?:my|the)|shook\s+(?:my|the))")
_FP_RE = re.compile(r"^\s*(?:\*+|_+)?I\s+" + _FP_ACT + r"\b")
_DECISION_RE = re.compile(r"\byou\s+(?:(?:decide|agree|accept|choose|vote|promise|resolve)|(?:decided|agreed|accepted|chose|voted|promised|resolved))\b", re.IGNORECASE)
_YOU_SAY_RE = re.compile(r"(?:^|[.!?\n]\s*|,\s*|\b(?:and|then)\s+)you\s+(?:say|said|reply|replied|answer|answered|tell|told|whisper|whispered|ask|asked|add|added)\b[^\"\u201c\n]{0,40}[:,]?\s*[\"\u201c]", re.IGNORECASE)
# ORW-1062: whole-word verb forms (a stem substring let "devote" excuse "you vote" and "agreement" excuse "you agreed")
_DECISION_FORMS = {
    "decide": {"decide", "decides", "decided", "deciding"}, "agree": {"agree", "agrees", "agreed", "agreeing"}, "accept": {"accept", "accepts", "accepted", "accepting"},
    "choose": {"choose", "chooses", "chose", "chosen", "choosing"}, "vote": {"vote", "votes", "voted", "voting"}, "promise": {"promise", "promises", "promised", "promising"},
    "resolve": {"resolve", "resolves", "resolved", "resolving"},
}
_DECISION_VERB_OF = {f: k for k, forms in _DECISION_FORMS.items() for f in forms}
# a conditional, a modal or a future fact is not a decision the narrator made for the player ("Whatever you decide, ...", "You vote tomorrow.")
_COND_BEFORE_RE = re.compile(r"\b(?:whatever|whichever|whoever|however|whenever|if|when|once|unless|before|until|whether|should|would|could|might|may|can|will|won't|shall|going\s+to|about\s+to|have\s+to|need\s+to|must)\b[^.!?]*$", re.IGNORECASE)
_FUTURE_AFTER_RE = re.compile(r"^[^.!?]*\b(?:tomorrow|later|soon|eventually|next\s+\w+|in\s+the\s+morning|at\s+the\s+(?:next|upcoming))\b", re.IGNORECASE)
_ECHO_RE = re.compile(r"\b(?:repeat(?:s|ed|ing)?|echo(?:es|ed|ing)?|parrot(?:s|ed|ing)?|mimic(?:s|ked|king)?|asks?\s+it\s+back|throws?\s+it\s+back|hands?\s+it\s+back|back\s+at\s+you)\b", re.IGNORECASE)


def _decision_is_a_fact(outside: str, m: "re.Match[str]", pm_words: List[str]) -> bool:
    """True when the unquoted text states a decision the narrator made for the player: a main-clause, unconditional, not-future `you <decision verb>` the player's own message does not hold as a whole word."""
    if _COND_BEFORE_RE.search(outside[:m.start()]) or _FUTURE_AFTER_RE.match(outside[m.end():]):
        return False
    verb = _DECISION_VERB_OF.get(m.group(0).split()[-1].lower())
    return not (verb and any(w in _DECISION_FORMS[verb] for w in pm_words))


_ATTRIB_RE = re.compile(r"\byou(?:'ve|\s+have)?\s+(?:said|told|asked|wrote|typed|say|mentioned|put\s+it|called|promised)\b", re.IGNORECASE)
_LABELLED_QUOTE_RE = re.compile(r"[\w'’.\- ]{2,40}[—–-]\s*[\"“]")  # `Name — "` the speaker label in front of a houseguest line


def _norm_words(s: Any) -> List[str]:
    return re.sub(r"[^\w\s]|_", "", str(s or "").lower().replace("’", "'").replace("'", "")).split()


def _player_questions(msg: Any) -> List[List[str]]:
    """The word lists of the question sentences in the player's own message."""
    return [_norm_words(x) for x in re.split(r"(?<=[.!?\n])", str(msg or "")) if x.endswith("?")]


def _has_run(words: List[str], player: List[List[str]], n: int, must_touch_from: int = 0) -> bool:
    """True when `words` holds n consecutive words that also appear consecutively in `player`; the run must END at or after index `must_touch_from` (so it includes new words)."""
    if len(words) < n:
        return False
    grams = {tuple(q[i:i + n]) for q in player for i in range(len(q) - n + 1)}
    return any(tuple(words[i:i + n]) in grams for i in range(max(0, must_touch_from - n + 1), len(words) - n + 1))


def _quoted_spans(unit: str, in_quote: bool) -> List[str]:
    """The text inside quotes in `unit` (an open quote at the unit start counts; a dangling open quote runs to the end)."""
    out: List[str] = []
    cur: List[str] = []
    open_q = in_quote
    for ch in unit:
        if ch in '"“' and not open_q:
            open_q = True
        elif ch in '"”“' and open_q:
            open_q = False
            out.append("".join(cur))
            cur = []
        elif open_q:
            cur.append(ch)
    if open_q and cur:
        out.append("".join(cur))
    return out


class PlayerVoiceState:
    """Per-turn carry across the streamed chunks: a first-person line just withheld (its unattributed quote follows), whether a withheld quote is still open, the recent words already shown."""

    def __init__(self) -> None:
        self.after_first_person = False
        self.dropping_quote = False
        self.recent_words: List[str] = []


def screen(text: str, player_msg: Any, state: Optional[PlayerVoiceState] = None, *, in_quote: bool = False, force: bool = False) -> Tuple[str, List[Tuple[str, str]]]:
    """(kept text, [(fact, withheld sentence)]). Whole sentences only; the kept text is the original minus those sentences. Fail-open: any problem returns the text unchanged."""
    try:
        if not text or not (force or enabled()) or not str(player_msg or "").strip():
            return text, []
        st = state if state is not None else PlayerVoiceState()
        pm_words = _norm_words(player_msg)
        pm_norm = " ".join(pm_words)
        pm_q = _player_questions(player_msg)
        kept: List[str] = []
        dropped: List[Tuple[str, str]] = []
        q_open = in_quote or st.dropping_quote  # a quote being withheld is open in the raw stream even though its opening mark was never shown
        for part in _parts(text):
            outside, q_after = _scan_quotes(part, q_open)
            blank = not part.strip()
            fact: Optional[str] = None
            if st.dropping_quote:
                fact = FACT_FIRST_PERSON  # the rest of a quoted answer the player never typed
                st.dropping_quote = bool(q_after)
            elif st.after_first_person and not blank:
                st.after_first_person = False
                if re.match(r"^\s*[\"\u201c]", part) and not _LABELLED_QUOTE_RE.match(part):
                    inner = " ".join(_norm_words(" ".join(_quoted_spans(part, False))))
                    if inner and inner not in pm_norm:  # an unlabelled quoted line straight after a first-person line: the player's answer, never typed
                        fact = FACT_FIRST_PERSON
                        st.dropping_quote = bool(q_after)
            if fact is None and not q_open and _FP_RE.match(outside):
                fact = FACT_FIRST_PERSON
                st.after_first_person = True
                st.dropping_quote = bool(q_after)  # an opening quote glued to the end of the sentence belongs to the answer that follows
            if fact is None and not q_open:
                ys = _YOU_SAY_RE.search(part)
                if ys and "you" in outside.lower():
                    inner = " ".join(_norm_words(" ".join(_quoted_spans(part[ys.end() - 1:], False))))
                    if inner and inner not in pm_norm:  # a line the narrator wrote for the player
                        fact = FACT_SPEECH
                        st.dropping_quote = bool(q_after)
            if fact is None and not q_open and "?" not in outside and not _HEDGE_RE.search(outside):
                m = _DECISION_RE.search(outside)
                if m and _decision_is_a_fact(outside, m, pm_words):
                    fact = FACT_DECISION
            if fact is None and (q_open or '"' in part or "\u201c" in part or "\u201d" in part):
                qw = _norm_words(" ".join(_quoted_spans(part, q_open)))
                if qw and pm_q and "?" in part and not _ATTRIB_RE.search(part) and not _ECHO_RE.search(text):  # ORW-1062: a houseguest echoing a question back is normal speech
                    opening = bool(_LABELLED_QUOTE_RE.search(part)) and len(qw) >= _OPEN_RUN and _has_run(qw[:_OPEN_RUN], pm_q, _OPEN_RUN)
                    cross = _has_run(st.recent_words + qw, pm_q, _CROSS_RUN, must_touch_from=len(st.recent_words))
                    if opening or cross:
                        fact = FACT_RECITATION
            if fact is not None:
                dropped.append((fact, part))
            else:
                kept.append(part)
                st.recent_words = (st.recent_words + _norm_words(" ".join(_quoted_spans(part, q_open))))[-40:]
            q_open = q_after
        if not dropped:
            return text, []
        return "".join(kept), dropped
    except Exception:  # failsoft-ok: player-voice detector (fail-open: the text is emitted as today)
        return text, []


FACT_GESTURE = "gesture"
FACT_INNER = "inner"
FACT_ACTION = "action"
# ORW-1253 / ORW-1350: the COUNTER's own shapes (never used to cut). A sentence counts only when its subject is the player ("You ...", at the start of the sentence or of a
# clause joined by "and"/"then") and the verb is the present tense the narrator uses to MAKE the player act: past tense is a recollection ("You voted with the house last week"),
# "makes you wish" has the player as object, and a sentence a houseguest or a sign reports ("..., A reminds the room", "... is what the card says") is not the narrator's.
_ACTION_VERBS = {"walk", "head", "go", "move", "step", "sit", "stand", "leave", "cross", "climb", "follow", "join", "wander", "slip", "return", "run", "lean", "raise",
                 "grab", "take", "hand", "give", "pull", "push", "reach", "touch", "hold", "kneel", "knock", "open", "close"}
_SPEECH_VERBS = {"tell", "say", "ask", "answer", "reply", "whisper", "shout", "apologize", "apologise", "thank", "admit", "confess", "explain", "insist", "beg", "joke", "tease", "warn", "assure", "reassure"}
_DECISION_VERBS = {"decide", "agree", "accept", "choose", "vote", "promise", "resolve", "volunteer", "nominate", "refuse", "swear", "commit", "pledge", "offer", "betray", "flip"}
# a gesture counts when it is aimed at someone or stands alone ("You nod.", "You smile at A", "You kiss A"); aimed at a thing or used as an idiom ("You hug the wall", "You wave off the steam") it is not the player's social act
_GESTURE_ONLY = {"nod", "smile", "laugh", "shrug", "sigh", "wink", "grin", "frown", "hug", "kiss", "wave", "hesitate", "blush", "cry", "groan"}
_INNER_VERBS = {"wish", "hope", "resent", "regret", "trust", "forgive"}
_FEEL_ADJ = {"guilty", "proud", "ashamed", "torn", "relieved", "betrayed", "anxious", "nervous", "angry", "flattered", "insulted", "trapped", "sorry", "hurt", "jealous", "grateful"}
_ADVERBS = {"also", "then", "just", "quickly", "slowly", "quietly", "gently", "finally", "simply", "calmly", "carefully", "softly", "now", "still", "immediately", "suddenly"}
_PERSON_WORDS = {"him", "her", "them", "everyone", "everybody", "someone", "somebody", "anyone", "nobody", "each", "both", "the"}  # "the" only with a person noun, checked below
_PERSON_NOUNS = {"houseguest", "houseguests", "group", "room", "house", "others", "hoh", "nominee", "nominees", "jury", "host", "camera", "cameras"}
_REPORT_VERBS = {"says", "said", "reminds", "reminded", "tells", "told", "claims", "claimed", "insists", "insisted", "whispers", "whispered", "recalls", "recalled", "notes",
                 "noted", "adds", "added", "announces", "announced", "reads", "jokes", "joked", "thinks", "believes", "swears", "swore", "hears", "heard", "points"}
_CLAUSE_YOU_RE = re.compile(r"(?:^\s*(?:[*_]+\s*)?|[,;:]\s+(?:and\s+|then\s+|but\s+)?|\s(?:and|then)\s+|\b(?:realize|realise|know|understand|sense)\s+(?:that\s+)?)you\s+", re.IGNORECASE)
# ORW-1618: a hyphen keeps a word whole only between parts of the same case ("Jo-Ann", "well-known"); a dash glued between a name and a lower-case word ("Kai-and") splits
_UP = "A-Z\u00c0-\u00d6\u00d8-\u00de"
_WORD_RE = re.compile(r"[" + _UP + r"](?:[^\W\d_]|['’])*(?:-[" + _UP + r"](?:[^\W\d_]|['’])*)*|[^\W\d_](?:[^\W\d_]|['’])*(?:-(?![" + _UP + r"])[^\W\d_](?:[^\W\d_]|['’])*)*")


def _name_words(s: Any) -> List[str]:
    """ORW-1618: the words of a name, a hyphenated name kept whole ("Jo-Ann" -> "joann", never "jo"). `_spaced_words` is its spaced form, so a typed "Jo Ann" still reads as "Jo-Ann"."""
    return _norm_words(s)


def _spaced_words(s: Any) -> List[str]:
    return _norm_words(str(s or "").replace("-", " "))
# the counter's own hedge list: the shared one also holds "promise", "swear" and "when", which would hide the very commitments it counts (a conditional before the clause is `_COND_BEFORE_RE`'s)
_COUNTER_HEDGE_RE = re.compile(r"\b(?:maybe|perhaps|suppose|supposing|wonder\w*|what\s+if|hypothetical\w*|almost|nearly)\b", re.IGNORECASE)


def _reported(outside: str) -> bool:
    """True when a reporting verb in the sentence has a subject other than the player ("A reminds the room", "the card says"): the sentence is someone else's account."""
    words = _WORD_RE.findall(outside)
    for i, w in enumerate(words):
        if w.lower() in _REPORT_VERBS and not (i > 0 and words[i - 1].lower() == "you"):
            return True
    return False


def _aimed_at_someone(after: List[str]) -> bool:
    """For a gesture: True when nothing follows (the gesture stands alone), or it is aimed at a person (a name, a pronoun, "at/to/toward ..."), never at a thing or as an idiom."""
    if not after:
        return True
    nxt = after[0]
    low = nxt.lower()
    if low in ("at", "to", "toward", "towards", "back", "and"):
        return True
    if low in ("off", "away", "down", "up", "out"):
        return False
    if nxt[:1].isupper():
        return True
    if low == "the":
        return len(after) > 1 and after[1].lower() in _PERSON_NOUNS
    return low in _PERSON_WORDS


def _clause_verbs(rest: str) -> List[Tuple[str, List[str]]]:
    """The verb heads of a "you ..." clause and the words after each: "lean in and kiss A on the cheek" -> [("lean", [...]), ("kiss", ["A", "on", ...])]. Stops at the clause's end."""
    clause = re.split(r"[,;:.!?\u2014]|\s[\u2013-]\s", rest, maxsplit=1)[0]
    words = _WORD_RE.findall(clause)
    out: List[Tuple[str, List[str]]] = []
    i = 0
    expect = True
    while i < len(words):
        w = words[i].lower()
        if expect:
            if w in _ADVERBS:
                i += 1
                continue
            out.append((w, words[i + 1:]))
            expect = False
        elif w in ("and", "then"):
            expect = True
        i += 1
    return out


# ORW-1253: three shapes the counter missed, each judged by meaning.
#  - a decision in the progressive ("you're voting out A"): read as the decision verb itself;
#  - a decision aimed at a houseguest the player's own message never names ("you're voting out A" when the player only said they were unsure): the player's use of the verb does not
#    make the TARGET theirs;
#  - a feeling the narrator settles for the player in the negative ("you realise you can't trust A").
_DECISION_ING = {"voting": "vote", "deciding": "decide", "agreeing": "agree", "accepting": "accept", "choosing": "choose", "promising": "promise", "resolving": "resolve",
                 "volunteering": "volunteer", "nominating": "nominate", "refusing": "refuse", "swearing": "swear", "committing": "commit", "pledging": "pledge",
                 "betraying": "betray", "flipping": "flip", "offering": "offer"}
_PROGRESSIVE_RE = re.compile(r"\byou(?:['\u2019]re|\s+are)\s+(" + "|".join(_DECISION_ING) + r")\b", re.IGNORECASE)
_NEG_AUX = {"can't", "cannot", "cant", "don't", "dont", "couldn't", "couldnt"}
_NOT_A_NAME = {"I", "I'm", "I've", "I'll", "I'd", "HOH", "Head", "Household", "Veto", "Power", "Diary", "Room"}


# ORW-1618: "you and A (and B) <verb>": the player is part of the subject, so the verb after the coordinated names is the player's act too
def _strip_with_you(rest: str) -> str:
    """ "and A (and B) nod ..." -> "nod ...": a chain of names (each word capitalised, any letter; "I" is never one) joined by "and", then a lower-case word. Otherwise unchanged."""
    toks = list(re.finditer(r"\S+", rest))
    if not toks or toks[0].group().lower() != "and":
        return rest
    i, names = 1, 0
    while i < len(toks):
        w = toks[i].group().rstrip(",")
        if w.lower() == "the" and names == 0:
            i += 1
            continue
        if w[:1].isupper() and w not in _NOT_A_NAME:
            names += 1
            i += 1
            continue
        if names and w.lower() == "and":
            names = 0
            i += 1
            continue
        break
    while i < len(toks) and names and toks[i].group().lower() in ("both", "each"):   # "You and A both nod": the quantifier belongs to the subject
        i += 1
    if i < len(toks) and names and toks[i].group()[:1].islower():
        return rest[toks[i].start():]
    return rest
# ORW-1618: a decision in the perfect ("you've decided to ...", "you have agreed to ...") is made now, like the present; a perfect followed by anything else is the record
# ("you've voted with the majority every week") and stays a recollection
_PERFECT_RE = re.compile(r"\byou(?:['\u2019]ve|\s+have)\s+(?:(?:already|just|finally|now)\s+)?(decided|resolved|chosen|agreed|promised|committed|pledged|sworn|volunteered)\b(?=\s+(?:to|that)\b|\s*[,.:;!?—-]|\s*$)", re.IGNORECASE)


# the grammar of a recap, read ONLY in the decision's own object (the words after the verb up to the clause's end): a counted, every-quantified or empty object right after "to"
# ("agreed to two deals", "to every deal", "to nothing"), a frequency or span adverbial ("so far", "since", "twice", "again", "three times"), or a closing "before" / "yet" / "ever" /
# "once" ("agreed to it before"). A word elsewhere in the sentence ("..., and nobody knows yet"), a time point ("before the ceremony", "this week") or a number in the act ("2-1") is not.
_RECAP_OBJ_RE = re.compile(r"^\s+to\s+(?:\d+\b(?!%)|every|each|nothing|no\s+one|nobody|none|two|three|four|five|six|several|many|a\s+few|few)\b", re.IGNORECASE)
# "since" is a span only with a time anchor ("since then", "since week one", "since the premiere", "ever since"); "since he lied" is "because"
_RECAP_ADV_RE = re.compile(r"\b(?:so\s+far|ever\s+since|since\s+(?:then|yesterday|last\s+\w+|(?:week|day|night)\s+\w+|the\s+(?:start|beginning|premiere|first\s+\w+))|twice|thrice|again|\w+\s+times)\b|"
                           r"\b(?:before|yet|ever|once)\s*$", re.IGNORECASE)
# a frequency adverbial set off by commas right after the verb ("you've volunteered, twice now, to be a pawn") is a recap too
_RECAP_COMMA_RE = re.compile(r"^\s*,\s*(?:ever\s+since|so\s+far|again|twice|thrice|\w+\s+times)(?:\s+now)?\s*,", re.IGNORECASE)
_RECAP_TAIL_RE = re.compile(r"^[,;:\u2014]\s*(?:ever\s+since|since\s+then|so\s+far|before|again|twice|\w+\s+times)\s*[.!]?\s*$", re.IGNORECASE)   # "..., ever since."


def _perfect_to_simple(outside: str) -> str:
    """ "you've decided to" / "you have agreed to" -> "you decide to" / "you agree to" (decision verbs only, only before "to", "that" or the sentence end). A perfect whose own object
    recaps the record ("you've agreed to every deal so far", "you've agreed to two deals") or commits to nothing is left as it is."""
    def fold(m: "re.Match[str]") -> str:
        rest = outside[m.end():]
        obj = re.split(r"[,;:.!?\u2014]", rest, maxsplit=1)[0]
        if _RECAP_OBJ_RE.match(obj) or _RECAP_ADV_RE.search(obj) or _RECAP_TAIL_RE.match(rest[len(obj):]) or _RECAP_COMMA_RE.match(rest):
            return m.group(0)
        return "you " + _PAST_OF[m.group(1).lower()]
    return _PERFECT_RE.sub(fold, outside)


def _progressive_to_simple(outside: str) -> str:
    """ "you're voting" / "you are voting" -> "you vote" (decision verbs only), so the clause reader sees the act."""
    return _PROGRESSIVE_RE.sub(lambda m: "you " + _DECISION_ING[m.group(1).lower()], outside)


_GENERIC_CAPS = {"house", "houseguest", "houseguests", "nominee", "nominees", "jury", "juror", "jurors", "hoh", "head", "household", "veto", "power", "diary", "room",
                 "big", "brother", "america", "week", "day", "night", "final", "block", "eviction", "everyone", "the"}


# ORW-1618 review round 3: a preposition or a time word after a chain of names modifies the object ("out A and B before the ceremony", "with A and B for the week"); a verb after it
# starts a new clause ("and A and B nod")
_OBJ_MODIFIER = {"before", "after", "during", "until", "for", "at", "in", "on", "with", "by", "from", "without", "this", "tonight", "today"}


_COMPOUND_MODIFIERS = {"eviction", "veto", "nomination", "nominations", "hoh", "house", "jury", "finale", "premiere", "diary", "live", "power", "weekly", "final"}


_PHRASE_DETERMINERS = {"the", "a", "an", "my", "your", "his", "her", "their", "our", "this", "that", "next", "last", "whole", "entire", "same", "every", "each", "one", "two", "three", "few", "rest"}


def _modifier_phrase_closes(rest: List[str], j: int) -> bool:
    """True when the modifier at `rest[j]` ("before", "for", "tonight" ...) heads a noun phrase of determiners plus ONE head noun (optionally "of" and a second such phrase) that ends the
    words or runs into an "and"; False when another word follows the head noun, a verb of a new clause."""
    p = j + 1
    if rest[j].lower() in ("tonight", "today"):
        return p == len(rest) or rest[p].lower() == "and"
    for _ in range(2):
        while p < len(rest) and rest[p].lower() in _PHRASE_DETERMINERS:
            p += 1
        while p < len(rest) - 1 and rest[p].lower() in _COMPOUND_MODIFIERS:
            p += 1   # "the next eviction ceremony": the house's own words that modify the head noun
        if p >= len(rest):
            return False   # a modifier with no noun
        p += 1   # the head noun
        if p < len(rest) and rest[p].lower() == "of":
            p += 1
            continue
        break
    return p == len(rest) or rest[p].lower() == "and"


def _joined_targets(rest: List[str]) -> int:
    """After an "and": the length of a chain of capitalised runs joined by "and" that ENDS the clause or is followed by a modifier of the object (more targets: "out A and B",
    "out A and B before the ceremony"); 0 when the same chain is followed by another word, the subject of a new clause ("and A and B nod")."""
    k = 1 if rest[:1] and rest[0].lower() == "then" else 0   # "and then B": a second target in order
    while True:
        j = k
        while j < len(rest) and rest[j][:1].isupper() and rest[j] not in _NOT_A_NAME:
            j += 1
        if j == k:
            return 0
        if j == len(rest):
            return j
        if rest[j].lower() in _OBJ_MODIFIER:
            # ORW-1618 follow-up: the modifier is a short noun phrase that ENDS the object or runs into another "and" ("A and B before the ceremony"); a word after the phrase's
            # head noun is a verb that opens a new clause ("and Max in the kitchen cheers": Max is that clause's subject, not a second target)
            return j if _modifier_phrase_closes(rest, j) else 0
        if rest[j].lower() != "and":
            return 0
        k = j + 1


def _object_span(after: List[str]) -> List[str]:
    """The decision's own object: the words after the verb up to the next clause joined by "then"/"but"/"while" or by an "and" that opens another clause ("agree to the deal and B nods" ->
    "to the deal"). An "and" that joins two TARGETS is kept ("vote out A and B" -> "out A and B"): the capitalised run after it ends the clause or is itself joined by another "and"."""
    out: List[str] = []
    i = 0
    while i < len(after):
        w = after[i]
        lw = w.lower()
        if lw in ("then", "but", "while", "as", "before", "after"):
            break
        if lw == "and":
            n = _joined_targets(after[i + 1:])
            if n:   # the chain is more targets: keep it, and read on (a modifier after it stays in the object)
                out.extend(after[i:i + 1 + n])
                i += 1 + n
                continue
            break
        out.append(w)
        i += 1
    return out


def _player_caps(player_msg: Any) -> Optional[set]:
    """The names the player typed as names: words capitalised in the MIDDLE of a sentence ("I" and each sentence's first word excluded, a possessive "'s" taken off, normalised the same
    way as every other word so "D'Angelo" is "dangelo"). None when there are none: a phone capitalises "I" and the first word, so a message typed without any other capital says nothing
    about case ("I vote out kai")."""
    caps: set = set()
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", str(player_msg or "")):
        for n, w in enumerate(_WORD_RE.findall(sentence)):
            if n == 0 or not w[:1].isupper() or re.fullmatch(r"I(?:['\u2019](?:m|ve|ll|d))?", w):
                continue
            caps.update(_name_words(re.sub(r"['\u2019]s$", "", w)))
            caps.update(_spaced_words(re.sub(r"['\u2019]s$", "", w)))
    return caps or None


def _typed_as_name(word: str, pm_set: set, pm_caps: Optional[set], pm_aux: Optional[set] = None) -> bool:
    """The player's message holds `word`, capitalised mid-sentence unless it carries no such capital at all (then case says nothing). ORW-1618: with no capitals to read, a word that
    sits in the two places right before one of the player's own decision verbs ("I will vote") is that verb's helper or subject, never its target."""
    if word not in pm_set:
        return False
    if pm_caps is None:
        return word not in (pm_aux or ())
    return word in pm_caps


_SUBJECT_PRONOUNS = {"i", "me", "you", "we", "us", "he", "him", "she", "her", "they", "them"}


def _aux_slot(player_msg: Any, names: Any = ()) -> set:
    """ORW-1618: the words in the two places right before a decision verb in the player's own message ("I will vote" -> {"i", "will"}). Not a slot word: one joined by "and"/"or"/"with"
    to a subject (a pronoun or a cast first name: "me and will vote", a co-actor; "i wait and will vote" joins a verb, so "will" is the helper), or one inside an earlier act's object
    ("i vote out will and agree": "will" is the vote's target)."""
    out: set = set()
    for clause in re.split(r"[.!?;,\n]", str(player_msg or "")):
        toks = _name_words(clause)
        taken: set = set()
        for i, t in enumerate(toks):
            if t in _DECISION_VERB_OF or t in _DECISION_ING or t in _PAST_OF or t in _DECISION_VERBS:
                for j in range(max(0, i - 2), i):
                    if j in taken or (j > 1 and toks[j - 1] in ("and", "or", "with") and (toks[j - 2] in _SUBJECT_PRONOUNS or toks[j - 2] in names)):
                        continue
                    out.add(toks[j])
                taken.update(range(i + 1, i + 1 + len(_object_span(toks[i + 1:i + 1 + _OBJ_SCAN_MAX]))))
    return out


_OBJ_SCAN_MAX = 40   # ORW-1618: each decision verb's object is read up to this many words, so a long message is read whole in bounded time (an object is a phrase, not a document)


def _player_targets(player_msg: Any) -> frozenset:
    return _player_targets_of(str(player_msg or ""))


@functools.lru_cache(maxsize=32)
def _player_targets_of(player_msg: str) -> frozenset:
    """ORW-1618: the words the player typed as the OBJECT of one of their own decision verbs ("I vote out Kai, not Grant" -> {"out", "kai"}; a word right after "not"/"never" is
    refused, not chosen). A surname counts as typed only from here: an everyday word elsewhere in the message ("I grant Kai safety") is not a target."""
    out: set = set()
    for clause in re.split(r"[.!?;,\n]", str(player_msg or "")):
        words = _WORD_RE.findall(clause)
        for i, w in enumerate(words):
            if w.lower() in _DECISION_VERB_OF or w.lower() in _DECISION_ING or w.lower() in _PAST_OF or w.lower() in _DECISION_VERBS:
                span = _object_span(words[i + 1:i + 1 + _OBJ_SCAN_MAX])
                for j, x in enumerate(span):
                    if not (j > 0 and span[j - 1].lower() in ("not", "never")):
                        out.update(_name_words(re.sub(r"['\u2019]s$", "", x)))
                        out.update(_spaced_words(re.sub(r"['\u2019]s$", "", x)))
    return frozenset(out)


def _unique_surname(member: List[str], members: List[List[str]]) -> bool:
    """ORW-1618: the member's surname names only them on the cast list (a surname two houseguests share says neither)."""
    return len(member) > 1 and sum(1 for m in members if len(m) > 1 and m[-1] == member[-1]) == 1


def _resolve_member(flat: List[str], members: List[List[str]]) -> Optional[List[str]]:
    """The cast member (a normalised full name) a run of capitalised words names: the full name, its first word, or a lone surname only one member has. None when the run is nobody
    on the cast list, or a surname several members share."""
    for m in members:
        if flat == m or (flat and flat[0] == m[0] and len(flat) <= len(m) and m[:len(flat)] == flat):
            return m
    if len(flat) == 1:
        for m in members:
            if flat[0] == m[-1] and _unique_surname(m, members):
                return m
    return None


def _names_new_target(after: List[str], pm_words: List[str], player_msg: Any = "", cast: Optional[List[str]] = None) -> bool:
    """True when the decision's object names a houseguest the player's own message does not. A name is a run of capitalised words in the object span (a coordinated clause after
    "and" is another subject, never the target); generic house words ("the House", "the Nominee") are not names. A run is the player's own when its whole phrase is in their message,
    or any of its distinctive words (two letters or more, not generic) is ("I vote out A" covers "A Surname")."""
    # the player's own words with a possessive taken off ("Kai's deal" -> "Kai"), so it matches the narrator's "Kai's" stripped the same way
    nm_words = _name_words(re.sub(r"['\u2019]s\b", "", str(player_msg))) if str(player_msg or "").strip() else pm_words
    pm_set = set(nm_words)
    # "will" after a subject ("I will vote out the nominee") is the modal, not the houseguest called Will: with no capitals typed, case cannot say otherwise, so the word is not the player's name
    # unless it also stands somewhere a name does ("vote out will").
    # Read on the raw text, so punctuation and case count: "I vote for you, Will." has a comma between "you" and Will (a name said to someone), where "you will" has none (the modal).
    _raw = str(player_msg or "")
    _wills = len(re.findall(r"\bwill\b", _raw, re.I))
    _modals = len(re.findall(r"\b(?:i|we|you|they|he|she|it|who|that)[ \t]+will\b", _raw, re.I))
    if _wills and _modals >= _wills:
        pm_set.discard("will")
    pm_caps = _player_caps(player_msg)   # None when the player typed no capitals: then case says nothing
    pm_norm = " " + " ".join(nm_words) + " "
    pm_norm_sp = " " + " ".join(_spaced_words(re.sub(r"['\u2019]s\b", "", str(player_msg)))) + " "   # "Jo Ann" typed for "Jo-Ann"
    runs: List[List[str]] = []
    cur: List[str] = []
    for w in _object_span(after) + [""]:
        w2 = re.sub(r"'s$", "", w.replace("\u2019", "'"))   # "Houseguest A's" is Houseguest A
        if w2[:1].isupper() and w2 not in _NOT_A_NAME:
            cur.append(w2)
            continue
        if cur:
            runs.append(cur)
        cur = []
    named = [c for c in (cast or []) if _name_words(c)]
    members = [_name_words(c) for c in named]
    pm_targets = _player_targets(player_msg)
    # a word the player typed as one of their own acts' targets is a name even when the same word also sits in a helper slot ("i will vote out will")
    pm_aux = (_aux_slot(player_msg, {m[0] for m in members}) - pm_targets) if pm_caps is None else set()

    def spaced_typed(words: List[str]) -> bool:   # a hyphenated name the player typed with a space ("Jo Ann"), capitalised unless they typed no capitals
        return len(words) > 1 and (" " + " ".join(words) + " ") in pm_norm_sp and (pm_caps is None or words[0] in pm_caps)
    for run in runs:
        flat = [y for r in run for y in _name_words(r)]
        member = _resolve_member(flat, members)
        if member is None and named:   # ORW-1618 review round 3: "Jo Ann Smith" written for the cast's "Jo-Ann Smith" (two spaced words or more, so a lone "Jo" is not "Jo-Ann")
            sp = [y for r in run for y in _spaced_words(r)]
            hit = [k for k, c in enumerate(named) if len(sp) > 1 and _spaced_words(c)[:len(sp)] == sp]
            member = members[hit[0]] if hit else None
        if member is not None:   # the cast list names who this is: the player's own when they gave the full name or typed the first name as a name
            whole = named[members.index(member)]
            # the first-name shortcut does not hold when the reply gives a full name and the player gave a DIFFERENT full name with that first name ("Alex Reed" is not "Alex Jones")
            other_full = len(flat) > 1 and any(o != member and len(o) > 1 and o[0] == member[0] and (" " + " ".join(o) + " ") in pm_norm for o in members)
            if (" " + " ".join(member) + " ") in pm_norm or (not other_full and _typed_as_name(member[0], pm_set, pm_caps, pm_aux)):
                continue
            if (" " + " ".join(_spaced_words(whole)) + " ") in pm_norm_sp or spaced_typed(_spaced_words(whole.split()[0])):
                continue
            if _unique_surname(member, members) and member[-1] in pm_targets and _typed_as_name(member[-1], pm_set, pm_caps, pm_aux):   # ORW-1618: the player chose the surname only this member has
                continue
            return True
        distinctive = [x for x in flat if x not in _GENERIC_CAPS]
        if not distinctive:
            continue  # "the House", "the Nominee": a group or a role, not a houseguest the narrator picked
        if (" " + " ".join(flat) + " ") in pm_norm and (len(flat) > 1 or (flat[0] not in pm_aux if pm_caps is None else flat[0] in pm_caps)):
            continue
        # the player's own when they typed the run's FIRST word as a name (capitalised, unless they typed no capitals at all): "I vote out Kai" covers "Kai" and "Kai Brooks", never
        # "Lena Brooks" (a shared surname is not the same houseguest), and a lowercase modal "will" is not the houseguest called Will
        if len(distinctive[0]) >= 2 and _typed_as_name(distinctive[0], pm_set, pm_caps, pm_aux):
            continue
        if spaced_typed([y for r in run for y in _spaced_words(r)]):
            continue
        return True
    return False


_PAST_OF = {"committed": "commit", "committing": "commit", "flipped": "flip", "flipping": "flip", "swore": "swear", "sworn": "swear", "chose": "choose", "chosen": "choose",
            "betrayed": "betray", "offered": "offer", "pledged": "pledge", "nominated": "nominate", "refused": "refuse", "volunteered": "volunteer", "resolved": "resolve",
            "promised": "promise", "agreed": "agree", "accepted": "accept", "decided": "decide", "voted": "vote"}


_NEG_TOKENS = {"not", "never", "cannot", "cant", "dont", "doesnt", "didnt", "couldnt", "wont", "wouldnt", "shouldnt"}
_NEG_HELPERS = {"really", "ever", "even", "actually", "quite", "just", "still", "also"}


def _affirmed_words(player_msg: Any, pm_words: List[str]) -> List[str]:
    """The player's words minus any word a negation sits right before, or one helper word before ("not voting", "won't vote", "don't really vote"): "I'm not volunteering" does not make
    "You volunteer" their act, while "I can't wait to vote out A", "No I vote out A" and "Never mind I vote out A" keep the act they then state."""
    pm = str(player_msg or "")
    if not pm.strip():
        return pm_words
    out: List[str] = []
    for clause in re.split(r"[.!?;,\n]", pm):
        toks = _norm_words(clause)
        for i, t in enumerate(toks):
            prev = toks[i - 1] if i > 0 else ""
            before = toks[i - 2] if i > 1 else ""
            if prev in _NEG_TOKENS or (prev in _NEG_HELPERS and before in _NEG_TOKENS):
                continue
            out.append(t)
    return out


def _player_forms(pm_words: List[str]) -> set:
    """The player's own act words with the decision forms folded to their base ("voting" -> "vote", "volunteering" -> "volunteer"), so the narrator's restatement of the player's own act is theirs."""
    out = set(pm_words)
    for w in pm_words:
        if w in _PAST_OF:
            out.add(_PAST_OF[w])
        if w in _DECISION_ING:
            out.add(_DECISION_ING[w])
        if w in _DECISION_VERB_OF:
            out.add(_DECISION_VERB_OF[w])
        if w.endswith("s") and w[:-1] in _DECISION_VERBS:
            out.add(w[:-1])
        if w.endswith("ed") and (w[:-1] in _DECISION_VERBS or w[:-2] in _DECISION_VERBS):
            out.add(w[:-1] if w[:-1] in _DECISION_VERBS else w[:-2])
    return out


_PM_NEG_RE = re.compile(r"\b(?:not|never|cannot|can'?t|don'?t|doesn'?t|couldn'?t|won'?t|no\s+longer)\b", re.IGNORECASE)


_NEG_PIECE_MAX = 300   # characters of a feeling's target read after the verb: a name typed further away than this is not its target


def _player_said_negative_feeling(verb: str, after: List[str], player_msg: Any) -> bool:
    """True when the player's own message holds the same feeling in the negative about the same target ("I can't trust A" covers "You can't trust A", never "You can't trust B"): the
    narrator's object (`after`, the words past the feeling verb) names nobody the player's clause does not."""
    pm = str(player_msg or "").replace("\u2019", "'")
    for clause in re.split(r"[.!?;\n]", pm):
        prev = 0
        uses = list(re.finditer(r"\b" + re.escape(verb) + r"\b", clause, re.IGNORECASE))
        for n, m in enumerate(uses):
            # ORW-1618 review rounds 3-4: each use of the feeling is read on its own. Its negative sits before it, after the previous use and in its own comma-clause ("I trust A, not B"
            # holds no negative feeling about A); its target is what follows it up to the next comma ("I don't trust A, but I trust B" is negative about A only)
            head = re.split(r",", clause[prev:m.start()])[-1]
            prev = m.end()
            stop = m.start() + _NEG_PIECE_MAX
            end = clause.find(",", m.start(), stop)   # the search itself is bounded: commas beyond the limit cannot affect the piece (a comma-free run was quadratic)
            if end >= 0:
                stop = end
            if n + 1 < len(uses):
                stop = min(stop, uses[n + 1].start())   # a later use of the feeling reads its own target ("I don't trust A but I trust B" is negative about A only)
            piece = clause[m.start():stop]
            if _PM_NEG_RE.search(head) and not _names_new_target(after, _norm_words(piece), piece):
                return True
    return False


_SPEECH_INFLECT = {"said": "say", "says": "say", "told": "tell", "tells": "tell", "replied": "reply", "replies": "reply", "whispered": "whisper", "whispers": "whisper",
                   "asked": "ask", "asks": "ask", "answered": "answer", "answers": "answer", "added": "add", "adds": "add", "admitted": "admit", "admits": "admit",
                   "murmur": "murmur", "murmurs": "murmur", "murmured": "murmur", "mutter": "mutter", "mutters": "mutter", "muttered": "mutter"}
_AFTER_QUOTE_YOU_RE = re.compile(r"^[\s,;:]*(?:and\s+)?you\s+([^\W\d_]+)\b", re.IGNORECASE)


def _quote_then_you_say(part: str, outside: str, q_open_before: bool, pm_norm: str) -> bool:
    """ORW-1253: a quoted line followed by "you whisper / you say ..." whose words the player never typed: the narrator wrote the player's speech (the mirror of `You say, "..."`)."""
    if q_open_before or not re.match(r"^\s*[\"\u201c]", part):
        return False
    m = _AFTER_QUOTE_YOU_RE.match(outside)
    if not m:
        return False
    verb = m.group(1).lower()
    if verb not in _SPEECH_VERBS and verb not in _SPEECH_INFLECT:
        return False
    inner = " ".join(_norm_words(" ".join(_quoted_spans(part, False))))
    return bool(inner) and inner not in pm_norm


# ORW-1618 slice 2: the particle a vote takes decides which act it is: "with" sides with its object, "out" / "against" / "off" evict it. "to" (an infinitive carries the act), "for"
# (it can mean either) and no particle are not judged. A particle is judged by its OBJECT: the narrator changed the act only when it applies one act to the very houseguest the
# player gave the other act ("I vote with A" -> "You vote out A"); "with the majority" or "with a heavy heart" is about someone or something else.
_ACT_PARTICLES = {"with": "with", "out": "evict", "against": "evict", "off": "evict"}
_I_WORD_RE = re.compile(r"I(?:['\u2019](?:m|ve|ll|d))?")
_ARTICLES = {"the", "a", "an", "my", "your", "his", "her", "their", "our"}


def _obj_key(words: List[str]) -> frozenset:
    """The words that say who an object is: its names (generic house words dropped), else its plain words without articles ("the House" -> {"house"})."""
    kept = [w for w in words if not (w.lower() in _ARTICLES and not w[:1].isupper())]   # an article is a lower-case word; a capital "A" is a name ("Houseguest A")
    flat = [y for w in kept for y in _name_words(re.sub(r"['\u2019]s$", "", w))]
    named = [x for x in flat if x not in _GENERIC_CAPS]
    return frozenset(named or flat)


def _opens_i_clause(words: List[str], j: int) -> bool:
    """ "I ..." at `j` opens the next clause, unless it is the letter of a role label after a capitalised word ("Houseguest I")."""
    return bool(_I_WORD_RE.fullmatch(words[j])) and not (words[j] == "I" and j > 0 and words[j - 1][:1].isupper() and words[j - 1] not in _NOT_A_NAME)


def _particle_object(words: List[str]) -> List[str]:
    """The object a particle takes: the words after it up to the clause's end, the next particle, an infinitive "to", or a clause joined by "and"."""
    out: List[str] = []
    span = _object_span(words)
    for j, w in enumerate(span):
        if w.lower() in _ACT_PARTICLES or w.lower() == "to" or _opens_i_clause(span, j):   # "I ..." opens the next clause
            break
        out.append(w)
    return out


def _same_target(a: frozenset, b: frozenset) -> bool:
    """ORW-1618: two object keys name the same target when one holds the other whole ("A" and "A Surname"); a shared word alone ("Delta" in "Alpha Delta" and "Bravo Delta") does not."""
    return bool(a) and bool(b) and (a <= b or b <= a)


_TIME_TAIL = frozenset({"tonight", "today", "tomorrow", "now", "later", "soon", "then", "eventually"})


def _player_acts(verb: str, player_msg: Any) -> List[Tuple[str, frozenset]]:
    """(act, object key) for each judged particle the player typed after their own use of `verb`: "I vote out A" and "I vote A out" -> ("evict", {A}); "with A and against B" -> both."""
    acts: List[Tuple[str, frozenset]] = []
    for clause in re.split(r"[.!?;\n]", str(player_msg or "")):
        words = _WORD_RE.findall(clause)
        for i, w in enumerate(words):
            if verb not in _player_forms([w.lower()]):
                continue
            if w.lower() == verb + "s":
                continue   # "Bravo votes out A": the third person is someone else's act, never the player's
            prev = [x.lower().replace("'", "").replace("\u2019", "") for x in words[max(0, i - 2):i]]
            if (prev[-1:] and prev[-1] in _NEG_TOKENS) or (len(prev) == 2 and prev[1] in _NEG_HELPERS and prev[0] in _NEG_TOKENS):
                continue   # ORW-1618: "I'm not voting with A", "I won't vote with A": a refused act is not the player's
            for j in range(i + 1, min(len(words), i + 1 + _OBJ_SCAN_MAX)):   # the message is read whole; each act up to `_OBJ_SCAN_MAX` words
                if _opens_i_clause(words, j):
                    break   # "..., I vote out A": the next clause is its own act
                act = _ACT_PARTICLES.get(words[j].lower())
                if act is None or words[j - 1].lower().replace("'", "").replace("\u2019", "") in _NEG_TOKENS:
                    continue   # "with A, not against B": a refused particle is not the player's act
                obj = [x for x in _particle_object(words[j + 1:j + 1 + _OBJ_SCAN_MAX]) if x.lower() not in _TIME_TAIL] or [x for x in words[i + 1:j] if x.lower() not in _ACT_PARTICLES]   # "vote A out": the object sits before the particle ("vote A out tonight": a time word is not the object)
                if obj:
                    acts.append((act, _obj_key(obj)))
    return acts


def _act_changed(verb: str, after: List[str], player_msg: Any) -> bool:
    """True when the narrator's decision applies one act to a houseguest the player gave the other act ("I vote with A" -> "You vote out A"). False when the narrator's particle is
    not judged, its object is not one the player named with the other act, or the player's verb took no judged particle."""
    mine = _ACT_PARTICLES.get(after[0].lower()) if after else None
    if mine is not None:
        # each joined target is judged on its own ("I vote with A and against B" then "You vote out A and B": B was given evict, A was not)
        groups: List[List[str]] = [[]]
        for w in _particle_object(after[1:]):
            if w.lower() == "and":
                groups.append([])
            else:
                groups[-1].append(w)
        keys = [k for k in (_obj_key(g) for g in groups if g) if k]
        if len(keys) > 1:
            acts = _player_acts(verb, player_msg)
            for k in keys:
                same = {act for act, theirs in acts if _same_target(k, theirs)}
                if same and mine not in same:
                    return True
            return False
        key = _obj_key(_particle_object(after[1:]))
    else:   # "You vote A out": the particle after a named object (capitalised words only, so "vote for A out of loyalty" is not an eviction)
        j = next((k for k, w in enumerate(after[:6]) if w.lower() in _ACT_PARTICLES), None)
        if not j or not all(w[:1].isupper() and w not in _NOT_A_NAME for w in after[:j]):
            return False
        mine, key = _ACT_PARTICLES[after[j].lower()], _obj_key(after[:j])
    if not key:
        return False
    # the acts the player gave this very target: changed only when they gave it the other act and never this one ("with A and against B" then "out B" is their own)
    same = {act for act, theirs in _player_acts(verb, player_msg) if _same_target(key, theirs)}
    return bool(same) and mine not in same


def _you_acts(outside: str, pm_words: List[str], player_msg: Any = "", cast: Optional[List[str]] = None) -> Optional[str]:
    """The kind of the first act this sentence writes for the player, or None."""
    if _reported(outside):
        return None
    outside = _perfect_to_simple(_progressive_to_simple(outside))
    aff_words = _affirmed_words(player_msg, pm_words)
    pm_forms = _player_forms(aff_words)
    for m in _CLAUSE_YOU_RE.finditer(outside):
        if _COND_BEFORE_RE.search(outside[:m.start()]):
            continue
        rest = outside[m.end():]
        rest = _strip_with_you(rest)
        if _FUTURE_AFTER_RE.match(rest):
            continue
        for verb, after in _clause_verbs(rest):
            verb = verb.replace("\u2019", "'")
            if verb in _NEG_AUX and after[:1] and after[0].lower() in _INNER_VERBS:   # "you can't trust A": a feeling settled for the player
                if _player_said_negative_feeling(after[0].lower(), after[1:], player_msg):   # unless the player typed that feeling themselves
                    continue
                return FACT_INNER
            if verb in _DECISION_VERBS and _names_new_target(after, pm_words, player_msg, cast):   # ORW-1253: a target the player never named is not theirs, whatever verb they used
                return FACT_DECISION
            if verb in pm_forms:   # the player's own message holds this act: it is theirs
                if verb in _DECISION_VERBS and _act_changed(verb, after, player_msg):   # ORW-1618: unless the narrator turned it into the other act
                    return FACT_DECISION
                continue
            if verb == "lie":   # "You lie to A" is speech; "You lie awake / still" is not
                if after[:1] and (after[0].lower() == "to" or after[0][:1].isupper()):
                    return FACT_SPEECH
                continue
            if verb in _GESTURE_ONLY:
                if _aimed_at_someone(after):
                    return FACT_GESTURE
                continue
            if verb in _DECISION_VERBS:
                if verb in _DECISION_VERB_OF and any(w in _DECISION_FORMS[_DECISION_VERB_OF[verb]] for w in aff_words):
                    continue
                return FACT_DECISION
            if verb in _SPEECH_VERBS:
                return FACT_SPEECH
            if verb in _ACTION_VERBS:
                return FACT_ACTION
            if verb in _INNER_VERBS:
                return FACT_INNER
            if verb == "want" and after[:1] and (after[0].lower() in ("to", "this", "that", "him", "her", "them", "it", "out", "in") or after[0][:1].isupper()):
                return FACT_INNER
            if verb == "feel" and after[:1] and after[0].lower() in _FEEL_ADJ and (len(after) == 1 or after[1].lower() in ("about", "that", "for", "at", "toward", "towards", "when", "because", "and", "as", "to", "with", "of", "by")):
                return FACT_INNER
    return None


def spoken_for(text: Any, player_msg: Any, state: Optional[PlayerVoiceState] = None, *, in_quote: bool = False, cast: Optional[List[str]] = None) -> List[Tuple[str, str]]:
    """ORW-1253 / ORW-1350 - the COUNTER: [(kind, sentence)] for every sentence of a DELIVERED reply that speaks, acts or decides for the player. It only reads: it never removes or
    alters text (turn contract, rule 4). The cut's structural shapes (a first-person line and its answer, a line written for the player, a recited player question) count by
    their kind; every other sentence is judged by `_you_acts`. Quoted houseguest speech, questions and hedges never count. Fail-open (any problem counts nothing)."""
    try:
        if not text or not str(player_msg or "").strip():
            return []
        pm_words = _norm_words(player_msg)
        pm_norm = " ".join(pm_words)
        _, dropped = screen(text, player_msg, state, in_quote=in_quote, force=True)
        out: List[Tuple[str, str]] = []
        structural = {sent for k, sent in dropped if k != FACT_DECISION}
        out.extend((k, x) for k, x in dropped if k != FACT_DECISION)  # the decision shape is re-judged below with the tense and report rules
        q_open = in_quote
        for part in _parts(text):
            outside, q_after = _scan_quotes(part, q_open)
            q_before, q_open = q_open, q_after
            if part in structural or not part.strip():
                continue
            if _quote_then_you_say(part, outside, q_before, pm_norm):
                out.append((FACT_SPEECH, part))
                continue
            if "?" in outside or _COUNTER_HEDGE_RE.search(outside):
                continue
            kind = _you_acts(outside, pm_words, player_msg, cast)
            if kind:
                out.append((kind, part))
        return out
    except Exception:  # failsoft-ok: the counter reads only (fail-open: counts nothing)
        return []

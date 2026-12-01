"""ORW-377 - "zero clocks in the house" (Ryne, playtest 2026-11-15).

Like the real show, the house has no clocks: the narrator and the houseguests name the PART OF THE DAY, never a clock time. PRESENTATION ONLY. The engine keeps its internal clock (day schedule, sleep debt,
bedtime, wake hour, due events all run on it, untouched); this module only changes what the narrator is HANDED and what the player is SHOWN. One switch, the FE setting `zero_clocks` (default ON), read per
call so it flips with no restart; OFF => every function here is an identity / returns False and the old behaviour is byte-identical.

Pure helpers, no I/O beyond the settings read. Fail-open everywhere.
"""
from __future__ import annotations

import json
import re
from typing import Any, Optional


def zero_clocks_on() -> bool:
    try:
        from src.settings import get_setting
        return bool(get_setting("zero_clocks", True))
    except Exception:  # failsoft-ok: presentation-only setting read; default ON
        return True


def band_for_minutes(minute_of_day: int) -> str:
    """The seven spoken bands; mirrors `clockBandFor` in src/engine/timeOfDay.ts (the engine's own band for the narrator prompt)."""
    h = (minute_of_day % 1440) / 60.0
    if h < 2:
        return "late night"
    if h < 8:  # ORW-392: early morning runs from 2am to the house's wake-up call (the old "small hours" band is gone)
        return "early morning"
    if h < 11.5:
        return "morning"
    if h < 13.5:
        return "midday"
    if h < 16:
        return "afternoon"
    if h < 20:
        return "evening"
    return "night"


_LABEL_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*(am|pm)(?:,\s*Day\s+(\d+))?\s*$", re.IGNORECASE)
_LABEL_ANY_RE = re.compile(r"\b(\d{1,2}):(\d{2})\s*(am|pm)\b(?:,\s*Day\s+(\d+))?", re.IGNORECASE)


def _minutes(h: int, m: int, ap: str) -> int:
    return ((h % 12) + (12 if ap.lower() == "pm" else 0)) * 60 + m


def band_label(label: Any) -> Optional[str]:
    """"4:15am, Day 5" -> "early morning, Day 5"; None when it is not an engine clock label."""
    mm = _LABEL_RE.match(label) if isinstance(label, str) else None
    if not mm:
        return None
    band = band_for_minutes(_minutes(int(mm.group(1)), int(mm.group(2)), mm.group(3)))
    return band + (f", Day {int(mm.group(4))}" if mm.group(4) else "")


def narrator_clock(label: Any) -> str:
    """What a narrator-facing note may quote of the engine clock: the band label when zero clocks is ON (and the label parses), else the raw label."""
    s = str(label) if label is not None else ""
    if zero_clocks_on():
        return band_label(s) or s
    return s


def _scrub_obj(o: Any) -> Any:
    if isinstance(o, dict):
        out = {}
        for k, v in o.items():
            if k == "clockLabel" and isinstance(v, str):
                out[k] = band_label(v) or v
            elif k == "minutesUntil":
                continue  # a count of in-game minutes is a clock reading; `phase`/`tomorrow` already say when
            else:
                out[k] = _scrub_obj(v)
        return out
    if isinstance(o, list):
        return [_scrub_obj(x) for x in o]
    return o


def scrub_tool_output(text: Any) -> Any:
    """The tool result the MODEL reads: `clockLabel` becomes the band label and `minutesUntil` is dropped. Non-JSON text only has an engine clock label swapped. OFF / any hiccup => unchanged."""
    if not isinstance(text, str) or not text or not zero_clocks_on():
        return text
    try:
        if "clockLabel" not in text and "minutesUntil" not in text and not _LABEL_ANY_RE.search(text):
            return text
        try:
            data = json.loads(text)
        except Exception:
            data = None
        if isinstance(data, (dict, list)):
            return json.dumps(_scrub_obj(data), indent=2)
        return _LABEL_ANY_RE.sub(lambda m: band_for_minutes(_minutes(int(m.group(1)), int(m.group(2)), m.group(3))) + (f", Day {int(m.group(4))}" if m.group(4) else ""), text)
    except Exception:  # failsoft-ok: presentation-only scrub; the raw text stands (fail open)
        return text


# ---- the guard: a clock-time SENTENCE is dropped, never the scene ----
# DETECTED (a stated reading of the clock): H:MM ("6:15", "8:15 in the morning"), a number + am/pm ("3am", "3 a.m."), "N o'clock", "quarter/half past|to N", "twenty past six", "N in the
# morning/afternoon/evening" ("three in the morning"), "it's eight-thirty" / "at seven fifteen", "twelve noon/midnight", "noon/midnight sharp|exactly|on the dot".
# DELIBERATELY ALLOWED: plain "noon"/"midnight" (bands people say naturally), durations ("for two hours", "an hour later"), counts and days ("three of us", "7 days", "Day 4"), a bare "at eight" / "at nine".
_HW = r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\d{1,2})"
_TO_FORM_RE = re.compile(r"\b(?:five|ten|twenty(?:[- ]five)?)(?:\s+minutes)?\s+(?:to|till|until)\s+" + _HW + r"\b(?!\s+(?:minutes?|hours?|days?|weeks?|people|of|more|times|seconds?|years?))", re.IGNORECASE)
_TALLY_BEFORE_RE = re.compile(r"\b(?:votes?\s+of|voted|vote\s+was|vote\s+came\s+to|score\s+of|split)\s*$", re.IGNORECASE)  # review of #2767: the pair directly follows a tally phrase ("a vote of five to two", "voted five to two") - NOT "voted at ten to eight"
_TALLY_AFTER_RE = re.compile(r"\s*(?:votes?|majority|split)\b", re.IGNORECASE)  # "five to two vote"
_CLOCK_TIME_RES = (
    re.compile(r"(?<![\d:.])\d{1,2}:[0-5]\d(?![\d:])"),
    re.compile(r"(?<![\w.])\d{1,2}\s?(?:a\.?m\.?|p\.?m\.?)(?![\w])", re.IGNORECASE),
    re.compile(r"\b" + _HW + r"\s+o[’']?\s?clock\b", re.IGNORECASE),
    re.compile(r"\b(?:(?:a\s+)?quarter|half)\s+(?:past|to|after|till|until)\s+" + _HW + r"\b", re.IGNORECASE),
    re.compile(r"\b(?:five|ten|twenty(?:[- ]five)?)(?:\s+minutes)?\s+(?:past|after)\s+" + _HW + r"\b", re.IGNORECASE),
    # review of #2657: "ten to eight" too. The to-form is its own constant (`_TO_FORM_RE`): a vote tally reads the same ("by a vote of five to two"), see `sentence_states_zero_clock_time_raw`
    _TO_FORM_RE,
    re.compile(r"(?<![\w:.])\d{1,2}\.[0-5]\d\s?(?:a\.?m\.?|p\.?m\.?)(?![\w])", re.IGNORECASE),  # review of #2657: "9.15am" / "4.30pm"
    re.compile(r"(?<!\bno )(?<!\bany )(?<!\bevery )(?<!\bsome )(?<!\beach )(?<!\bthe )(?<!\bfor )\b" + _HW + r"\s+in\s+the\s+(?:morning|afternoon|evening)\b", re.IGNORECASE),
    re.compile(r"\b(?:it(?:'s|’s|\s+is)|at|by|around|about)\s+" + _HW + r"[- ](?:fifteen|thirty|forty[- ]five|oh[- ]\w+)\b", re.IGNORECASE),
    re.compile(r"\btwelve\s+(?:noon|midnight)\b|\b(?:noon|midnight)\s+(?:sharp|exactly)\b|\bexactly\s+(?:at\s+)?(?:noon|midnight)\b|\b(?:noon|midnight)\s+on\s+the\s+dot\b", re.IGNORECASE),
)


# ORW-1208: "ten to one she folds by Friday" is betting odds, not the clock. A bare to-form ("ten to one") is a clock reading only when nothing marks it as odds:
# odds are followed by a subject and its verb ("she folds", "Dre walks"), or by "odds/shot/chance/says/on". A time word before it ("at", "it's", "by") always reads as the clock.
_ODDS_AFTER_CASED_RE = re.compile(r"\s*(?:(?:she|he|they|you|I|we|it|that|this|there)\b|[A-Z][a-z]+\s+[a-z’']+)")
_TIME_LEAD_RE = re.compile(r"\b(?:at|it(?:'s|’s|\s+is|\s+was)|by|around|about|until|till|since|from|before|after|gone|nearly|almost)\s+$", re.IGNORECASE)


def _is_odds(text: str, m) -> bool:
    if _TIME_LEAD_RE.search(text[:m.start()]):
        return False
    tail = text[m.end():]
    if re.match(r"\s*(?:in\s+the\s+(?:morning|afternoon|evening)|o[’']?\s?clock|a\.?m\.?|p\.?m\.?)\b", tail, re.IGNORECASE):
        return False
    return bool(re.match(r"\s*(?:odds|shot|chance|says?|on)\b", tail, re.IGNORECASE) or _ODDS_AFTER_CASED_RE.match(tail))


def _clock_matches(text: str):
    """Every clock-reading match in `text` (a tally or betting odds excluded), in order, non-overlapping."""
    found = []
    for r in _CLOCK_TIME_RES:
        for m in r.finditer(text):
            if r is _TO_FORM_RE and (_TALLY_BEFORE_RE.search(text[:m.start()]) or _TALLY_AFTER_RE.match(text[m.end():])):
                continue  # "By a vote of five to two, ...": a tally, so the eviction sentence must not be dropped as a clock reading
            if r is _TO_FORM_RE and _is_odds(text, m):
                continue  # ORW-1208: "Ten to one she folds by Friday."
            found.append((m.start(), m.end()))
    found.sort()
    out = []
    for a, b in found:
        if out and a < out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def sentence_states_zero_clock_time_raw(text: Any) -> bool:
    """Does `text` state a clock reading? Pure; independent of the setting (the caller gates on `zero_clocks_on`)."""
    if not isinstance(text, str) or not text:
        return False
    return bool(_clock_matches(text))


# ---- ORW-1208: the precise correction - a clock reading is REWORDED to its part of the day, never a reason to delete the sentence ----
# "When you're in the kitchen at two in the morning, do you do it?" -> "When you're in the kitchen in the early hours, do you do it?". The band comes from `band_for_minutes`
# (the engine's own bands). A reading whose half of the day cannot be told ("It's 6:15", "quarter past eight") is left as it is; the pre-emission guard still drops that
# sentence, and logs it.
_NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
_HOUR_TOKEN_RE = re.compile(r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b|(?<![\d:.])\d{1,2}(?![\d])", re.IGNORECASE)
_TAIL_RE = re.compile(r"\s*(?:(?P<ap>a\.?\s?m\.?|p\.?\s?m\.?)(?![\w])|in\s+the\s+(?P<part>morning|afternoon|evening)\b|(?P<night>at\s+night|tonight)\b|(?:sharp|exactly|on\s+the\s+dot)\b)", re.IGNORECASE)
_LEAD_COP_RE = re.compile(r"\b(?P<cop>it(?:'s|’s|\s+is|\s+was))\s+(?:(?:about|around|almost|nearly|just\s+after|past)\s+)?$", re.IGNORECASE)
_LEAD_PREP_RE = re.compile(r"\b(?P<prep>at|around|about|by|until|till|before|after|since|from|past)\s+$", re.IGNORECASE)
_INNER_PREP_RE = re.compile(r"^(?P<prep>at|around|about|by)\s+|^(?P<cop>it(?:'s|’s|\s+is))\s+", re.IGNORECASE)
_AT_FORM = {"late night": "late at night", "early morning": "in the early hours", "morning": "in the morning", "midday": "around midday",
            "afternoon": "in the afternoon", "evening": "in the evening", "night": "at night"}
_NOUN_FORM = {"late night": "late night", "early morning": "the early hours", "morning": "morning", "midday": "midday",
              "afternoon": "the afternoon", "evening": "evening", "night": "night"}


def _reading_minutes(span: str) -> Optional[int]:
    low = span.lower()
    if re.search(r"\bnoon\b", low):
        return 12 * 60
    if re.search(r"\bmidnight\b", low):
        return 0
    toks = [t.group(0).lower() for t in _HOUR_TOKEN_RE.finditer(span)]
    if not toks:
        return None
    pick = toks[-1] if re.search(r"\b(?:past|to|till|until|after)\b", low) else toks[0]
    h = _NUM_WORDS.get(pick) if not pick.isdigit() else int(pick)
    if h is None or not 0 <= h <= 24:
        return None
    if h > 12:
        return h * 60
    m = re.search(r"(?<![a-z])(a\.?\s?m\.?|p\.?\s?m\.?)(?![\w])|in\s+the\s+(morning|afternoon|evening)|(at\s+night|tonight)", low)
    if not m:
        return None  # half of the day unknown
    if m.group(1):
        pm = m.group(1).startswith("p")
    elif m.group(2):
        pm = m.group(2) != "morning"
    else:
        pm = h >= 6
    return ((h % 12) + (12 if pm else 0)) * 60


def soften_clock_readings(text: Any) -> "tuple[Any, list]":
    """Reword every clock reading in `text` to its part of the day. Returns (new text, [(old phrase, new phrase), ...]). A reading that cannot be placed in a part of the day
    leaves the WHOLE text unchanged (empty list), so the sentence-level backstop still sees it. Pure; independent of the setting (the caller gates on `zero_clocks_on`)."""
    if not isinstance(text, str) or not text:
        return text, []
    spans = _clock_matches(text)
    if not spans:
        return text, []
    out, changes, pos = [], [], 0
    for a, b in spans:
        tm = _TAIL_RE.match(text, b)
        if tm:
            b = tm.end()
        prep, cop = "", ""
        core = text[a:b]
        im = _INNER_PREP_RE.match(core)
        if im:
            prep, cop = (im.group("prep") or ""), (im.group("cop") or "")
            core = core[im.end():]
        else:
            cm = _LEAD_COP_RE.search(text[pos:a])
            lm = _LEAD_PREP_RE.search(text[pos:a])
            if cm:
                cop = cm.group("cop")
                a = pos + cm.start()
            elif lm:
                prep = lm.group("prep")
                a = pos + lm.start()
        minutes = _reading_minutes(text[a:b])
        if minutes is None:
            return text, []
        band = band_for_minutes(minutes)
        p = prep.lower()
        if cop:
            new = f"{cop} {_NOUN_FORM[band]}"
        elif p in ("", "at", "around", "about"):
            new = _AT_FORM[band]
        else:
            new = f"{prep} {_NOUN_FORM[band]}"
        before = text[pos:a]
        lead = ("".join(out) + before).rstrip(" \t")
        if not lead or lead[-1] in ".!?\n\"“‘(":
            new = new[:1].upper() + new[1:]
        if text[a:b].endswith(".") and not new.endswith("."):
            new += "."  # "It's 11 p.m." - the reading's own dot also ended the sentence
        out.append(before)
        out.append(new)
        changes.append((text[a:b], new))
        pos = b
    out.append(text[pos:])
    return "".join(out), changes

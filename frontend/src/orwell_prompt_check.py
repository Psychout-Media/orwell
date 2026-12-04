"""ORW-1476: the prompt check. Nothing checked the TEXT we send a model: a card was checked against itself and a photo against its card, but a prompt
that contradicts itself ("never ... work gear" beside "Wearing a navy work shirt") went out as it was and the model followed one side. This module
takes an assembled prompt (one string, or the messages of one call) and returns the contradictions in it from ONE growing table of rules.

A rule is a pair of clauses of one prompt that cannot both be followed: the general `ban` (a never / no / not / at most clause) and what the same
prompt `ask`s for. The table is `prompt_check_rules.json` (a byte-identical mirror of src/domain/promptCheckRules.json, which the TypeScript half
`src/domain/promptCheck.ts` reads for the engine's photo prompt). Two more checks need more than a pair of phrases and live here: an example
that uses a pronoun the same call pins the other way, and an example that uses a word the same prompt bans.

A hit is REPAIRED by a stated rule: the specific request wins and the ban is narrowed. It is recorded through `log_rings.record_soft_failure`
(RED on /admin/status even when corrected, the #1599 rule). It never blocks the game, never raises, and never sends the contradiction without a
record: when the checker itself fails the prompt goes as built and that failure is recorded too.

    guard_messages(messages, site="cast-genesis")   # what a call site uses: repaired copy of the messages, hits recorded
    guard_text(prompt, site="photo-brief")          # the same for one string (the final photo prompt)
    check_messages(messages) / check_text(text)     # hits only, no repair, no record (the report over recorded calls and the tests)

Adopt the `outcome` field from ORW-1470 in `_record` when it lands on log_rings.record_soft_failure (see the ORW-1470 note on ORW-1476).
Public text only: a hit names the rule, never the prompt's words.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Iterable, Optional

_TABLE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompt_check_rules.json")
_MAX_PASSES = 3  # a repair can only narrow a ban, so a few passes always settle; the bound is a guard against a bad table entry


@dataclass(frozen=True)
class Hit:
    code: str
    why: str
    winner: str


@lru_cache(maxsize=1)
def table() -> dict:
    with open(_TABLE_PATH, encoding="utf-8") as f:
        return json.load(f)


@lru_cache(maxsize=None)
def _re(pattern: str):
    return re.compile(pattern, re.I)


def _rule_hits(rule: dict, context: str) -> bool:
    if not _re(rule["ban"]).search(context) or not _re(rule["ask"]).search(context):
        return False
    unless = rule.get("unless")
    return not (unless and _re(unless).search(context))


# ---------------------------------------------------------------- the two checks that need more than a pair of phrases
_PINNED_RE = re.compile(r"PINNED gender presentation is '(man|woman|nonbinary)'", re.I)
_SKELETON_GENDER_RE = re.compile(r'"genderPresentation":\s*"(man|woman|nonbinary)"')
_EXAMPLE_RE = re.compile(r'Example:\s*"([^"]+)"')
_FORBIDDEN_PRONOUNS = {
    "man": re.compile(r"\b(?:she|her|hers|herself)\b", re.I),
    "woman": re.compile(r"\b(?:he|him|his|himself|he's)\b", re.I),
    "nonbinary": re.compile(r"\b(?:he|she|him|her|his|hers|himself|herself|he's|she's)\b", re.I),
}
_SWAPS = {
    "woman": (("he's", "she's"), ("he", "she"), ("his", "her"), ("him", "her"), ("himself", "herself")),
    "man": (("she's", "he's"), ("she", "he"), ("hers", "his"), ("her", "his"), ("herself", "himself")),
    "nonbinary": (("he's", "they're"), ("she's", "they're"), ("he", "they"), ("she", "they"), ("his", "their"), ("hers", "theirs"),
                  ("him", "them"), ("her", "them"), ("himself", "themself"), ("herself", "themself")),
}
EXAMPLE_PRONOUN_CODE = "example-pronoun-vs-pinned-gender"
_EXAMPLE_PRONOUN = Hit(EXAMPLE_PRONOUN_CODE,
                       "a quoted example uses a pronoun for the other gender while the same call pins this houseguest's gender and demands the matching pronouns",
                       "the pinned gender")


def pinned_gender(context: str) -> Optional[str]:
    m = _PINNED_RE.search(context or "") or _SKELETON_GENDER_RE.search(context or "")
    return m.group(1).lower() if m else None


def _example_pronoun_hit(context: str) -> bool:
    g = pinned_gender(context)
    if g is None or not re.search(r"\b(?:MUST|must) use the matching pronouns|PINNED gender", context):
        return False
    rx = _FORBIDDEN_PRONOUNS[g]
    return any(rx.search(m.group(1)) for m in _EXAMPLE_RE.finditer(context))


def _swap_pronouns(example: str, gender: str) -> str:
    out = example
    for old, new in _SWAPS[gender]:
        out = re.sub(r"\b" + re.escape(old) + r"\b", new, out, flags=re.I)
    return out


def _repair_example_pronouns(text: str, gender: str) -> str:
    return _EXAMPLE_RE.sub(lambda m: 'Example: "' + _swap_pronouns(m.group(1), gender) + '"', text)


_BAN_LIST_RE = re.compile(r"Never use (?:these words|the words?): ([^.]+)\.", re.I)
_EXAMPLE_INTRO_RE = re.compile(r"(?:\bfor\s+example\b|\be\.\s?g\.|\bExample:)", re.I)
EXAMPLE_BANNED_CODE = "example-uses-banned-word"
_EXAMPLE_BANNED = Hit(EXAMPLE_BANNED_CODE, "a quoted example uses a word the same prompt bans", "the example")


def _banned_words(text: str) -> list:
    out: list = []
    for m in _BAN_LIST_RE.finditer(text or ""):
        out.extend(w.strip().lower() for w in m.group(1).split(",") if w.strip())
    return out


def _example_strings(text: str) -> list:
    out: list = []
    for m in _EXAMPLE_INTRO_RE.finditer(text or ""):
        out.extend(re.findall(r'"([^"]{2,120})"', text[m.end():m.end() + 260]))
    return out


def _used_banned_words(text: str) -> set:
    bans, examples = _banned_words(text), _example_strings(text)
    return {w for w in bans if any(re.search(r"(?<![\w-])" + re.escape(w) + r"(?![\w-])", e, re.I) for e in examples)}


def _repair_banned_words(text: str, used: set) -> str:
    """Narrow the ban: the word comes out of the list the example uses it against."""
    def fix(m):
        kept = [w.strip() for w in m.group(1).split(",") if w.strip() and w.strip().lower() not in used]
        return m.group(0)[: m.start(1) - m.start(0)] + ", ".join(kept) + "."
    return _BAN_LIST_RE.sub(fix, text)


# ---------------------------------------------------------------- the check and the repair
def _context(parts: Iterable[str]) -> str:
    return "\n".join(p for p in parts if isinstance(p, str))


def _hits_in(context: str) -> list:
    hits = [Hit(r["code"], r["why"], r["winner"]) for r in table()["rules"] if _rule_hits(r, context)]
    if _example_pronoun_hit(context):
        hits.append(_EXAMPLE_PRONOUN)
    if _used_banned_words(context):
        hits.append(_EXAMPLE_BANNED)
    return hits


def check_text(text: str) -> list:
    """The contradictions in one assembled prompt. Pure: no repair, no record."""
    return _hits_in(text if isinstance(text, str) else "")


def _message_texts(messages) -> list:
    return [m.get("content") for m in (messages or []) if isinstance(m, dict) and isinstance(m.get("content"), str)]


def check_messages(messages) -> list:
    """The contradictions in the messages of one call, read together (a system prompt's example against the user message's pinned gender)."""
    return _hits_in(_context(_message_texts(messages)))


def _apply_fix(text: str, fix: dict) -> str:
    out = text
    for rep in fix.get("replace", []):
        out = re.sub(re.escape(rep["find"]), lambda _m, w=rep["with"]: w, out, count=1, flags=re.I)
    ins = fix.get("insert_before")
    if ins:
        m = _re(ins["find"]).search(out)
        if m:
            out = out[: m.start()] + ins["text"] + out[m.start():]
    return out


def _repair_pass(text: str, context: str) -> str:
    """One pass over `text`: every rule that hits in `context` (the whole call) narrows its ban inside this text. The specific request stands."""
    out = text
    for r in table()["rules"]:
        if _rule_hits(r, context):
            out = _apply_fix(out, r.get("fix", {}))
    g = pinned_gender(context)
    if g and _example_pronoun_hit(context):
        out = _repair_example_pronouns(out, g)
    used = _used_banned_words(context)
    if used:
        out = _repair_banned_words(out, used)
    return out


def repair_text(text: str) -> str:
    """The repaired prompt. A repair only narrows a ban, so a few passes settle it."""
    if not isinstance(text, str):
        return text
    out = text
    for _ in range(_MAX_PASSES):
        new = _repair_pass(out, out)
        if new == out:
            break
        out = new
    return out


def repair_messages(messages) -> list:
    """A repaired copy of the messages (the caller's list is never changed); a message that is not plain text is passed through."""
    msgs = list(messages or [])
    for _ in range(_MAX_PASSES):
        ctx = _context(_message_texts(msgs))
        new = [{**m, "content": _repair_pass(m["content"], ctx)} if isinstance(m, dict) and isinstance(m.get("content"), str) else m for m in msgs]
        if new == msgs:
            break
        msgs = new
    return msgs


# ---------------------------------------------------------------- what a call site uses
def _record(hit: Hit, site: str, user=None) -> None:
    try:
        from src import log_rings
        log_rings.record_soft_failure(
            "prompt-check:contradiction", f"{hit.code} ({hit.why})",
            corrected=f"the prompt was repaired: {hit.winner} wins and the ban is narrowed",
            site=site, rule=hit.code, user=user)
    except Exception:  # failsoft-ok: the recorder itself is down; the repair already happened and a WARN-level log below carries the rule code
        try:
            import logging
            logging.getLogger("orwell.prompt_check").warning("[prompt-check] %s at %s (recorder unavailable)", hit.code, site)
        except Exception:  # failsoft-ok: logger-self
            pass


def _record_checker_failure(e: Exception, site: str, user=None) -> None:
    try:
        from src import log_rings
        log_rings.record_soft_failure("prompt-check:checker-failed", e, corrected="the prompt is sent as built", site=site, user=user)
    except Exception:  # failsoft-ok: the recorder itself is down; nowhere left to write
        pass


def guard_messages(messages, site: str, user=None):
    """The messages of one casting call, repaired where they contradict themselves. Hits are recorded (never silent); the game is never blocked: on any
    error of the checker the messages go as built and that error is recorded. Returns a list (the same objects when there was nothing to do)."""
    try:
        hits = check_messages(messages)
        if not hits:
            return messages
        fixed = repair_messages(messages)
        for h in hits:
            _record(h, site, user)
        return fixed
    except Exception as e:  # failsoft-ok: the checker never blocks a casting call; its own failure is recorded just below
        _record_checker_failure(e, site, user)
        return messages


def guard_text(text: str, site: str, user=None) -> str:
    """The same for one assembled string (the final photo prompt)."""
    try:
        hits = check_text(text)
        if not hits:
            return text
        fixed = repair_text(text)
        for h in hits:
            _record(h, site, user)
        return fixed
    except Exception as e:  # failsoft-ok: the checker never blocks a photo; its own failure is recorded just below
        _record_checker_failure(e, site, user)
        return text

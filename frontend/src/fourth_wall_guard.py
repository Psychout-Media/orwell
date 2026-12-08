"""ORW-1055: a houseguest or the narrator must never name the game as a scene, script or take (the fourth wall).

A real model sometimes has an evictee say it is not the scene being played and to restart it elsewhere, or breaks character in the narrator's own voice. This is a TEXT CLASSIFIER (a detector, never
a pick, never player-facing text): a few narrow compiled patterns, fail-open (anything uncertain is NOT a break). It drops WHOLE sentences, wherever they sit in the chunk. ORW-1360: on a game turn (`game=True`) only a narrow self-identification list, and never text inside quotation marks. Vault-free: it sees the model's visible text only and keeps a bare counter.

Off by ORWELL_FOURTH_WALL_GUARD=0 (default on).
"""
import os
import re

_PATTERNS = tuple(re.compile(p, re.IGNORECASE) for p in (
    r"\b(?:not|isn['\u2019]?t|is\s+no\s+longer)\s+(?:the|a|this)\s+(?:same\s+)?scene\b",
    r"\b(?:restart|redo|replay|rewrite|reshoot)\s+(?:it|this|that|the)\s+(?:scene|take|script)?\s*(?:elsewhere|somewhere\s+else|from\s+the\s+top)\b",
    r"\b(?:restart|redo|replay|rewrite|reshoot)\s+(?:this|that|the)\s+(?:scene|take|script)\b",
    r"\bout\s+of\s+character\b|\bbreak(?:ing)?\s+character\b|\bstay(?:ing)?\s+in\s+character\b",
    r"\bas\s+an?\s+(?:AI|A\.I\.|language\s+model|assistant)\b",
    r"\b(?:the|this|your)\s+(?:narrator|game\s+master|simulation)\s+(?:cannot|can['\u2019]?t|won['\u2019]?t|is\s+unable)\b",
    r"\bthe\s+scene\s+(?:i['\u2019]?m|we['\u2019]?re|you['\u2019]?re)\s+(?:doing|playing|in)\b",
))
_SENTENCE = re.compile(r"[^.!?\n]*[.!?]+[\"\u201d\u2019)]*\s*|[^.!?\n]+$|\n")
_withheld = 0


def enabled() -> bool:
    return os.environ.get("ORWELL_FOURTH_WALL_GUARD", "1").strip().lower() not in ("0", "false", "off", "no")


def withheld_count() -> int:
    return _withheld


_QUOTE_CHARS = ("\"", "\u201c", "\u201d")
# ORW-1360 (R4-D4): on a GAME turn only a self-identification that can never be story text. "scene", "character", "assistant", "role" alone never trigger there.
_GAME_PATTERNS = tuple(re.compile(p, re.IGNORECASE) for p in (
    r"\bas\s+an?\s+(?:AI|A\.I\.)(?:\s+language\s+model|\s+assistant)?\s*,",   # the model's own form: "As an AI," / "As an AI language model," (comma directly after)
    r"\bas\s+a\s+language\s+model\s*,",
    r"\b(?:i\s+am|i['\u2019]?m)\s+an?\s+(?:AI|A\.I\.)(?=\s*[,.]|\s+language\s+model\b|\s+assistant\b)",
    r"\bmy\s+training\s+data\b",
))


def _legacy_sentence(s: str) -> bool:
    return bool(s) and len(s) <= 400 and any(p.search(s) for p in _PATTERNS)


def is_fourth_wall_sentence(sentence: str, game: bool = False) -> bool:
    """A narrator-voice sentence that names the game as a scene. `game`: ORW-1360, the narrowed list, and never a sentence with a quotation mark in it (a character SPEAKING). Ordinary chat: the original rule."""
    s = (sentence or "").strip()
    if not game:
        return _legacy_sentence(s)
    return bool(s) and len(s) <= 400 and "@[" not in s and not any(q in s for q in _QUOTE_CHARS) and any(p.search(s) for p in _GAME_PATTERNS)


def _quote_open(text: str, start: bool = False) -> bool:
    if not start:
        return text.count("\"") % 2 == 1 or text.count("\u201c") > text.count("\u201d")
    state = True
    for ch in text:
        if ch == "\"":
            state = not state
        elif ch == "\u201c":
            state = True
        elif ch == "\u201d":
            state = False
    return state


def fourth_wall_sentences(text: str, game: bool = False, in_quote: bool = False, opening: bool = False) -> "list[str]":
    """The sentences `strip_fourth_wall` removes (for the per-rule drop record). On a game turn a sentence inside a quote (opened earlier in the text or, `in_quote`, earlier in the round) is speech."""
    out, seen, first = [], "", True
    for m in _SENTENCE.finditer(text or ""):
        part = m.group(0)
        if is_fourth_wall_sentence(part, game) and not (game and (_quote_open(seen, in_quote) or not (opening and first))):
            out.append(part)
        if part.strip():
            first = False
        seen += part
    return out


def legacy_only_count(text: str, in_quote: bool = False, opening: bool = False) -> int:
    """ORW-1360: how many sentences the ordinary-chat rule would drop that the game rule keeps (a count only; never the text)."""
    try:
        from collections import Counter
        return sum((Counter(fourth_wall_sentences(text, False)) - Counter(fourth_wall_sentences(text, True, in_quote, opening))).values())
    except Exception:  # failsoft-ok: a counter never changes the text
        return 0


def strip_fourth_wall(text: str, game: bool = False, in_quote: bool = False, opening: bool = False) -> "tuple[str, int]":
    """Drop every sentence that breaks the fourth wall. Returns (kept, chars_dropped). Ordinary chat: quoted speech too, and a dropped sentence that closed a quote closes it on what is kept.
    `game` (ORW-1360, R4-D11): acts only on the FIRST sentence of the reply (`opening`: nothing shown yet this round), with no quotation mark or speaker tag, in the model's own self-identification form; anywhere else it keeps the text (the caller counts)."""
    try:
        out = ""
        dropped = 0
        first = True
        for m in _SENTENCE.finditer(text or ""):
            part = m.group(0)
            was_first = first
            if part.strip():
                first = False
            if is_fourth_wall_sentence(part, game) and not (game and (_quote_open(out, in_quote) or not (opening and was_first))):
                dropped += len(part)
                if not game and out.strip() and _quote_open(out) and (part.rstrip().endswith(("\"", "\u201d"))):
                    out = out.rstrip() + ("\u201d" if "\u201c" in out and out.count("\u201c") > out.count("\u201d") else "\"") + " "
                continue
            out += part
        if dropped == 0:
            return text, 0
        return out.lstrip(" ") if not (text or "").startswith(" ") else out, dropped
    except Exception:  # failsoft-ok: a detector error never withholds text
        return text, 0


def note_withheld() -> None:
    global _withheld
    _withheld += 1

"""ORW-1055: a houseguest or the narrator must never name the game as a scene, script or take (the fourth wall).

A real model sometimes has an evictee say it is not the scene being played and to restart it elsewhere, or breaks character in the narrator's own voice. This is a TEXT CLASSIFIER (a detector, never
a pick, never player-facing text): a few narrow compiled patterns, fail-open (anything uncertain is NOT a break). It drops WHOLE narrator-voice sentences, wherever they sit in the chunk; ORW-1360: never text inside quotation marks. Vault-free: it sees the model's visible text only and keeps a bare counter.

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


def is_fourth_wall_sentence(sentence: str) -> bool:
    """A narrator-voice sentence that names the game as a scene. ORW-1360: a sentence with a quotation mark in it is a character SPEAKING, never the model breaking character; it is not dropped."""
    s = (sentence or "").strip()
    return bool(s) and len(s) <= 400 and not any(q in s for q in _QUOTE_CHARS) and any(p.search(s) for p in _PATTERNS)


def _quote_open(text: str) -> bool:
    return text.count("\"") % 2 == 1 or text.count("\u201c") > text.count("\u201d")


def fourth_wall_sentences(text: str) -> "list[str]":
    """ORW-1360: the sentences `strip_fourth_wall` removes (for the per-rule drop record). A sentence inside a quote opened earlier in the text is speech and is not one."""
    out, seen = [], ""
    for m in _SENTENCE.finditer(text or ""):
        part = m.group(0)
        if is_fourth_wall_sentence(part) and not _quote_open(seen):
            out.append(part)
        seen += part
    return out


def strip_fourth_wall(text: str) -> "tuple[str, int]":
    """Drop every narrator-voice sentence that breaks the fourth wall. Returns (kept, chars_dropped). ORW-1360: quoted speech is never dropped (a houseguest may SAY "out of character"), so no quote is cut open."""
    try:
        out = ""
        dropped = 0
        for m in _SENTENCE.finditer(text or ""):
            part = m.group(0)
            if is_fourth_wall_sentence(part) and not _quote_open(out):
                dropped += len(part)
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

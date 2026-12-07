"""ORW-1305 (TC-4.6): out-of-character NOTES in a narrator reply, told apart by where they sit.

A note is a bracketed aside that is the model's machinery, not the scene: "(Planning: call recordInteraction next)", "[note to self: check the board]", "(advanceGame)". It holds no quote
mark and no line break, so cutting exactly its span can never unbalance a quote or swallow the speech beside it (today's sentence-level scrub took the next quote's opening with it and left
`mug." she asks.`).

- An EDGE note (nothing but white space before it, or nothing but white space after it, in the whole reply) is a separable ARTEFACT: it is stripped when what remains is a whole reply
  (`is_whole_reply`); otherwise it is treated as in-prose.
- An IN-PROSE note (prose on both sides) is a leak inside the scene. When the one check judges notes (its `planning-note` rule promoted), the reply is written again (TC-4.2); until then the
  stream scrub cuts exactly the note's span, never the sentence around it.

Pure; no I/O. The label list and the tool-name test are deliberately narrow: a bracketed stage direction ("(she laughs)", "[pause]") or an ordinary word is never a note."""
from __future__ import annotations

import re
from typing import List, NamedTuple, Tuple

# A label the model uses for its own process, followed by a colon, at the start of the bracket.
_LABEL = r"(?:planning|plan|note to self|internal note|gm note|narrator note|next step|next steps|todo|to-do|tool call|tool|ooc|out of character|debug|reasoning|thinking)"
# A call shape inside the bracket: a camelCase identifier followed by "(" or the word "next"/"now"/"call".
_CAMEL_CALL = r"\b[a-z]+[A-Z][A-Za-z]+\s*\("


def _tool_names() -> "frozenset[str]":
    try:
        from src.tool_schemas import ORWELL_GAME_TOOLS
        return frozenset(ORWELL_GAME_TOOLS)
    except Exception:  # failsoft-ok: no tool table, the label and call-shape tests still stand
        return frozenset()


_PLAIN = r"[^()\[\]\"“”\n]"
_INNER = rf"(?:{_PLAIN}|\({_PLAIN}{{0,120}}\)|\[{_PLAIN}{{0,120}}\]){{1,240}}"  # one level of nested brackets: a call's own "(...)" or "[...]" inside the note
_BRACKET_RE = re.compile(rf"[ \t]*(?:\(({_INNER})\)|\[({_INNER})\])")
_LABEL_RE = re.compile(rf"^\s*{_LABEL}\s*:", re.IGNORECASE)
_CALL_RE = re.compile(_CAMEL_CALL)


class Note(NamedTuple):
    start: int
    end: int  # text[start:end] is the note with the white space before it
    edge: bool  # True: nothing but white space before it, or nothing but white space after it, in the text given


def _is_note(inner: str) -> bool:
    inner = (inner or "").strip()
    if not inner:
        return False
    if _LABEL_RE.search(inner) or _CALL_RE.search(inner):
        return True
    names = _tool_names()
    return any(re.search(rf"(?<![A-Za-z]){re.escape(n)}(?![A-Za-z])", inner) for n in names if len(n) >= 6 and any(c.isupper() for c in n))


def find_notes(text: str) -> List[Note]:
    out: List[Note] = []
    t = text or ""
    for m in _BRACKET_RE.finditer(t):
        inner = m.group(1) if m.group(1) is not None else m.group(2)
        if not _is_note(inner):
            continue
        before, after = t[:m.start()], t[m.end():]
        out.append(Note(m.start(), m.end(), not before.strip() or not after.strip()))
    return out


_END_RE = re.compile(r"[.!?…][\"”’'*_)\]]*\s*$")
_START_RE = re.compile(r"^\s*[\"“'‘*_(\[@A-Z0-9]")
_TAG_TAIL_RE = re.compile(r"(?:@\[[^\]]+\]\s*[-–—:]?|^[A-Z][\w .'-]{0,40}[-–—:])\s*$")


def is_whole_reply(text: str) -> bool:
    """A reply that starts on a sentence's start, ends on a full stop (a closing quote or emphasis after it allowed), has balanced double quotes, and no paragraph that is only a speaker tag."""
    t = (text or "").strip()
    if not t or not _END_RE.search(t) or not _START_RE.match(t):
        return False
    if t.count('"') % 2 or t.count("“") != t.count("”"):
        return False
    return not any(_TAG_TAIL_RE.search(p.strip()) for p in t.split("\n") if p.strip())


def _remove(text: str, notes) -> str:
    """Cut each note's span (it already carries the spaces before it). Only at a cut is anything else touched: a space left before punctuation goes ("mug (note)." -> "mug."). Every other
    byte stays as it was (the stored-text mirror walks the text byte for byte)."""
    out, at = "", 0
    for n in sorted(notes, key=lambda n: n.start):
        out += text[at:n.start]
        at = n.end
        rest = text[at:]
        if rest[:1] in (".", ",", "!", "?", ";", ":") and out.endswith((" ", "\t")):
            out = out.rstrip(" \t")
        elif not out.strip():  # a note that opened the text: keep the white space that stood before it (a streamed chunk is not the reply's start), drop the white space after it
            out += text[n.start:n.end][: len(text[n.start:n.end]) - len(text[n.start:n.end].lstrip(" \t"))]
            at += len(rest) - len(rest.lstrip(" \t"))
    return out + text[at:]


def strip_edge_notes(text: str) -> Tuple[str, int, int]:
    """(text, stripped, in_prose): the edge notes stripped when the remainder is a whole reply; the count of in-prose notes left (an edge note whose removal would not leave a whole reply
    counts as in-prose and stays)."""
    notes = find_notes(text)
    edge = [n for n in notes if n.edge]
    inside = len(notes) - len(edge)
    if not edge:
        return text, 0, inside
    out = _remove(text, edge).strip()
    if is_whole_reply(out):
        return out, len(edge), inside
    return text, 0, inside + len(edge)


def cut_notes(text: str) -> Tuple[str, int]:
    """Every note's span cut (the stream path while the check does not judge notes): never a sentence, never a quote mark. (text, notes cut)."""
    notes = find_notes(text)
    if not notes:
        return text, 0
    return _remove(text, notes), len(notes)


def in_prose_notes(text: str) -> List[Note]:
    """The notes the one check judges: in-prose ones, plus edge ones whose removal would not leave a whole reply."""
    notes = find_notes(text)
    if not notes:
        return []
    _stripped, n, _inside = strip_edge_notes(text)
    return [x for x in notes if not x.edge] if n else notes

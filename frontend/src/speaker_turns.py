"""ORW-1028 - one speaker-turn seam for every guard that edits a reply.

A reply is a run of paragraphs. A SPEAKER TURN is one paragraph that opens with a speaker tag (`@[Name] - "line." narration "more line."`): the tag, every quote and the
narration after them belong to that one speaker. The reply guards (presence wall, role-claim strip, knowledge wall, player-voice guard, confession guard, the pre-display
withhold, the outcome guard) cut at SENTENCE level. When one of them cut the first sentence of a turn (the one that carries the tag) the rest of the turn stayed behind: a line
with no speaker, a quote with no opening mark. The player could not tell who was speaking.

`TurnSeam` sits after ALL the guards on the streamed chunk. It is given the chunk as the guards received it (`pre`) and as they left it (`post`), finds which sentences were
cut, and applies ONE rule: a turn that lost its head loses its whole body (the turn goes whole or not at all). It then keeps each paragraph's quote marks balanced (an orphan
closing mark is removed; a quote still open at the end of its paragraph is closed) and removes the blank lines a drop leaves behind. With `pre == post` (a whole stored text, an
offline replay) the same code reads the text on its own: a paragraph that starts with a blank is the residue of a head that was cut earlier.

Pure and fail-open: any hiccup returns `post` unchanged. No model call, no engine read."""
import re
from typing import List, Optional

TAG_RE = re.compile(r"@\[[^\]]+\]")
# ORW-1208: guards whose cut says nothing about WHO may speak (a clock idiom, a count, a vote word, a leaked word): when one of them cuts a turn's head sentence, the rest of the turn is still that
# speaker's and stays under a re-issued tag. A guard that cut the SPEAKER (presence wall, knowledge wall, player voice ...) is not in this set: its turn still goes whole.
REHEAD_GUARDS = frozenset({"zero-clock", "chyron-rail", "headcount-wall", "engine-count-wall", "leak-scrub", "fourth-wall", "scene-breaker", "scene-breaker-absence",
                          # ORW-1277 (TC-1.3, ADR 0023 step 5): closed-fact claim guards. What they cut is a claim about the board, the day or the count, never who may speak, so one removed
                          # sentence must not delete the rest of the houseguest's turn. NOT here: "house-awake" and "unbacked-sleep" (they also fire on a SLEEPER speaking or acting: the speaker is wrong, the turn goes
                          # whole, pinned by test_orw1028's asleep-speaker case), and every guard that cut the speaker (presence wall, knowledge wall, player voice, evicted placement).
                          "role-claim", "outcome-guard", "nominee-status", "met-everyone", "unbacked-morning", "clock-claim",
                          "wrong-tally-sentence", "early-claim-sentence", "refusal", "recital", "inline-planning", "comp-repeat"})
_SENT_SPLIT = re.compile(r"(?<=[.!?\n])")
_OPENER_PREV = " \t\n\u00a0-\u2013\u2014:([{*_"
_LEAD_CLOSER_RE = re.compile(r"^[ \t]*[\"\u201d\u2019']+")
_CLOSER_FOR = {'"': '"', "“": "”"}
_INCH_AFTER = re.compile(r"\d['’]\d{1,2}$")  # ORW-1383 (Y): the " in a height such as 6'2" is an inch mark, not a quote
_INCH_MARK = re.compile(r"(\d['’]\d{1,2})\"")


def _cut_by(sentence: str) -> Optional[str]:
    try:
        from src import guard_cuts
        return guard_cuts.cut_by(sentence)
    except Exception:  # failsoft-ok: unknown cause => the old whole-turn rule
        return None


def _awake_speaker(sentence: str) -> bool:
    try:
        from src import guard_cuts
        return guard_cuts.awake_speaker(sentence)
    except Exception:  # failsoft-ok: unknown => the old whole-turn rule
        return False


def split_parts(text: str) -> List[str]:
    """The sentence split every guard uses (a newline ends a part)."""
    return [p for p in _SENT_SPLIT.split(text or "") if p != ""]


def _align(pre: str, post: str) -> Optional[List[tuple]]:
    """[(part, kept_text_or_None)] for the sentences of `pre`, matched in order to what `post` kept.

    ORW-1028: a guard that REWRITES a sentence (confession deflection, role-claim strip, the player-voice guard) leaves text in `post` that is no part of `pre`. That used to fail the whole
    alignment, so the chunk was read on its own and a head cut in the same chunk was never seen (the headless lines reached the player). Now the text a rewrite put in is carried as
    its own kept part, and the sentences matched around it stay aligned. Returns None only when nothing of `pre` can be found in a non-empty `post`."""
    pos = 0
    out = []
    matched = 0
    for bp in split_parts(pre):
        rest = post[pos:]
        hit = None
        # a guard may trim the blanks a dropped sentence leaves at a line start and an orphan closing mark (ORW-455/479)
        for cand in (bp, bp.lstrip(" \t"), _LEAD_CLOSER_RE.sub("", bp, count=1), _LEAD_CLOSER_RE.sub("", bp, count=1).lstrip(" \t")):
            if cand and rest.startswith(cand):
                hit = cand
                break
        gap = ""
        if hit is None and len(bp.strip()) >= 12:
            # not at the cursor: the text up to it may be a sentence a guard rewrote (carried as its own kept part)
            idx = rest.find(bp)
            if idx > 0:
                gap, hit = rest[:idx], bp
        if hit is not None:
            gparts = split_parts(gap)
            run = []  # the unmatched parts right before this one are what the rewrite replaced: the rewritten text takes their place, in order
            while len(run) < len(gparts) and len(out) > len(run) and out[len(out) - 1 - len(run)][1] is None:
                run.append(len(out) - 1 - len(run))
            for slot, g in zip(reversed(run), gparts[:len(run)]):
                out[slot] = (out[slot][0], g)
            for g in gparts[len(run):]:
                out.append((g, g))
            out.append((bp, hit))
            pos += len(gap) + len(hit)
            matched += 1
            continue
        out.append((bp, None))
    tail = post[pos:]
    if tail.strip():
        if not matched and (pre or "").strip():
            return None
        for g in split_parts(tail):  # text a guard put in after the last matched sentence
            out.append((g, g))
    elif tail and not tail.strip(" \t"):
        out.append((tail, tail))  # ORW-1366 (R5-4): the blanks that sat before a sentence the guards are holding back (an aside still open) belong to what was kept; dropping them glued "settles.((Aside" together only when the aside spanned chunks
    return out


class TurnSeam:
    """Per-round state for the seam. `feed(pre, post)` returns the text to emit for one chunk; `finish()` returns what closes the round (a quote still open)."""

    def __init__(self, strict_residue: bool = False):
        self.strict_residue = strict_residue  # ORW-1028: a whole stored text: a later paragraph that starts with a blank is a cut head's body and goes whole, quote or not (the live seam saw the cut; the stored text did not)
        self.head_seen = False      # some part of the current paragraph was processed
        self.tagged = False         # the current paragraph's head carries a speaker tag
        self.drop_turn = False      # the rest of the current paragraph is dropped (its head was cut)
        self.cut_head = False       # an untagged head was cut by a guard (known cause)
        self.residue = False        # the paragraph starts with a blank: the head was cut before this text reached us
        self.open_quote: Optional[str] = None
        self.prev = ""              # last character emitted in the current paragraph
        self.tail = ""              # ORW-1383: the last few characters emitted in the current paragraph (an inch mark is read from them)
        self.emitted_any = False
        self.nl_run = 0             # consecutive newlines at the end of the emitted text
        self.pending: Optional[List[tuple]] = None  # ORW-1366: an untagged paragraph that opens with a quote mark is judged when it is COMPLETE (a paragraph end or the round's end); its parts wait here as (text, kept) meanwhile
        self.para_out = False       # something of the current paragraph was emitted
        self.cuts: List[str] = []   # kept parts the seam removed since the last `take_cuts()`
        self.dropped = 0            # parts removed beyond the guards' own cuts (for tests and logs)
        self.rehead_tag: Optional[str] = None   # ORW-1208: the tag of a head cut by an idiom-level guard; re-issued on the paragraph's next kept sentence
        self.reheads: List[tuple] = []          # (kept text as the guards left it, text with the tag), for the stored-text mirror
        self.repaired = 0           # quote marks removed or closed

    # ----- one chunk -------------------------------------------------------------------------------------------------
    def feed(self, pre: str, post: str) -> str:
        try:
            return self._feed(pre if pre is not None else post, post or "")
        except Exception:  # failsoft-ok: the seam never blocks a reply
            return post or ""

    def _feed(self, pre: str, post: str) -> str:
        pre, post = pre.replace("\r", ""), post.replace("\r", "")  # ORW-1383 (Y): a CRLF break is a plain line end (else "\r\n\r\n" came out as a mixed "\r\n\n")
        if not post and not pre:
            return post
        aligned = _align(pre, post) if pre != post else [(p, p) for p in split_parts(post)]
        if aligned is None:
            aligned = [(p, p) for p in split_parts(post)]  # a guard rewrote text: no cut information, read `post` on its own
        out: List[str] = []
        for idx, (part, kept) in enumerate(aligned):
            body = part.rstrip("\n")
            nls = len(part) - len(body)
            if kept is not None:
                kept = kept.rstrip("\n")
            if body.strip():
                self._content(body, kept, out)
            elif kept is not None and body:
                if not self.head_seen:
                    pass  # blanks at a paragraph head are residue: never emitted
                elif self.pending is not None:
                    self.pending.append((body, body))
                elif not self.drop_turn:
                    out.append(self._sweep(body))
            if nls:
                self._paragraph_end(out, nls)
        return "".join(out)

    def _content(self, body: str, kept: Optional[str], out: List[str]) -> None:
        at_head = not self.head_seen
        if at_head:
            self.head_seen = True
            self.tagged = bool(TAG_RE.match(body.lstrip()))
            if kept is not None and TAG_RE.match(body.lstrip()) and not TAG_RE.search(kept):
                kept = None  # ORW-1028: a guard rewrote the head and the tag went with it: same as a cut head, the whole turn goes
            if kept is None:
                if TAG_RE.search(body):
                    _by = _cut_by(body)
                    if _by in REHEAD_GUARDS or (_by == "house-awake" and _awake_speaker(body)):  # ORW-1564: a claim cut from an AWAKE houseguest's head: the speaker is right
                        self.rehead_tag = TAG_RE.search(body).group(0)  # ORW-1208: an idiom-level guard cut the head; the speaker is unchanged, so the rest keeps its speaker
                        self.cut_head = True
                    else:
                        self.drop_turn = True  # the head that carried the tag was cut: the whole turn goes
                        self.dropped += 1
                else:
                    self.cut_head = True   # an untagged head was cut: what follows is narration judged on its own
                return
            if kept[:1] in (" ", "\t") and not self.tagged and not self.cut_head:
                self.residue = True        # a paragraph never starts with a blank unless its head was cut before it reached us (cause unknown)
        elif kept is None:
            return  # a later sentence of a turn was cut: the turn stays (its quote marks are balanced below)
        if self.drop_turn:
            self._cut(kept)
            return
        text = kept if kept is not None else body
        lead_stripped = text.lstrip(" \t")
        if not self.para_out and (self.residue or self.cut_head):
            text = lead_stripped  # the blank a cut sentence leaves at a line start
        if self.rehead_tag and not self.para_out and not self.drop_turn and lead_stripped.strip():
            _was = kept if kept is not None else body  # the text as the guards left it (with its blanks), so the stored-text mirror finds it
            text = self.rehead_tag + " " + lead_stripped
            self.reheads.append((_was, text))
            self.rehead_tag, self.tagged, self.residue, self.cut_head = None, True, False, False
            lead_stripped = text
        if self.residue and self.strict_residue and self.emitted_any and not TAG_RE.search(lead_stripped):
            self.drop_turn = True  # the body of a head that was cut before this text was read
            self._cut(kept)
            return
        if self.residue and re.search(r'["\u201c\u201d]', lead_stripped) and not TAG_RE.search(lead_stripped):
            self.drop_turn = True  # a quote with no speaker behind a head that was cut before it reached us
            self._cut(kept)
            return
        if self.pending is not None:
            self.pending.append((text, kept))  # ORW-1366: the rest of a held paragraph
            return
        if not self.para_out and not self.tagged and lead_stripped[:1] in ('"', "\u201c"):
            # ORW-1366 (R5-4): whether this is a bare quote line depends on the WHOLE paragraph (`"Fierce." That is a strong answer.` is narration around a quote), never on the part that has arrived in this chunk:
            # the paragraph waits here and is judged at its end (a held paragraph is never lost: it is shown or removed whole, exactly as the whole text would be)
            self.para_out = True
            self.pending = [(text, kept)]
            return
        self.para_out = True
        out.append(self._sweep(text))

    def _resolve_pending(self, out: List[str]) -> None:
        """The held quote-led paragraph is complete: a bare quote line (no narration around the quote) goes whole, anything else is shown whole."""
        held, self.pending = self.pending or [], None
        if not held:
            return
        if self._narrated("".join(t for t, _k in held).lstrip(" \t")):
            for t, _k in held:
                out.append(self._sweep(t))
            return
        self.drop_turn = True  # a bare quote line with no speaker and no narration around it
        self._cut("".join(k for _t, k in held if k is not None))  # one cut for the whole paragraph, so the stored text loses exactly this run (part by part, a lone quote mark would be found elsewhere)

    def held_text(self) -> str:
        """The text of the paragraph the seam is holding (what it would show if the paragraph is kept)."""
        return "".join(t for t, _k in (self.pending or []))

    def release(self) -> str:
        """The round ends (or a caller must settle the paragraph now): the held paragraph is judged on what it holds and its text is returned. Nothing is held afterwards."""
        out: List[str] = []
        try:
            if self.pending is not None:
                self._resolve_pending(out)
        except Exception:  # failsoft-ok: the seam never blocks a reply
            out = [t for t, _k in (self.pending or [])]
            self.pending = None
        return "".join(out)

    def _cut(self, kept: Optional[str]) -> None:
        """A kept part the seam removes: counted, and listed in `cuts` so the caller can erase it from the stored text too."""
        self.dropped += 1
        if kept:
            self.cuts.append(kept)

    @staticmethod
    def _narrated(piece: str) -> bool:
        """A line that opens with a quote but names who speaks or what they do in the same sentence (`"Fine," Levi says.`)."""
        outside = re.sub(r'["“][^"”]*(?:["”]|$)', " ", piece)
        return len(re.findall(r"[A-Za-z]{2,}", outside)) >= 2

    def _paragraph_end(self, out: List[str], nls: int) -> None:
        if self.pending is not None:
            self._resolve_pending(out)
        if self.open_quote and not self.drop_turn:
            out.append(_CLOSER_FOR.get(self.open_quote, '"'))
            self.repaired += 1
        had_content = self.head_seen and not self.drop_turn
        self.head_seen = self.tagged = self.drop_turn = self.residue = self.para_out = self.cut_head = False
        self.rehead_tag = None
        self.open_quote = None
        self.prev = self.tail = ""
        if not (had_content or self.emitted_any):
            return  # leading blank lines of a reply
        room = max(0, 2 - self.nl_run)
        take = min(nls, room)
        if take:
            out.append("\n" * take)
            self.nl_run += take

    def _sweep(self, s: str) -> str:
        """`s` with orphan closing marks removed, tracking the open quote."""
        buf = []
        for ch in s:
            if ch == '"' and _INCH_AFTER.search(self.tail):
                pass  # ORW-1383 (Y): an inch mark is kept and opens or closes nothing
            elif ch == '"':
                if self.open_quote == '"':
                    self.open_quote = None
                elif self.open_quote is None:
                    if self.prev == "" or self.prev in _OPENER_PREV:
                        self.open_quote = '"'
                    else:
                        self.repaired += 1
                        continue  # an orphan closing mark: its opener was cut
            elif ch == "“":
                if self.open_quote is None:
                    self.open_quote = "“"
            elif ch == "”":
                if self.open_quote == "“":
                    self.open_quote = None
                elif self.open_quote is None:
                    self.repaired += 1
                    continue
            buf.append(ch)
            self.prev = ch
            self.tail = (self.tail + ch)[-6:]
        text = "".join(buf)
        if text:
            self.emitted_any = True
            self.nl_run = 0
        return text

    def take_reheads(self) -> List[tuple]:
        r, self.reheads = self.reheads, []
        return r

    def take_cuts(self) -> List[str]:
        cuts, self.cuts = self.cuts, []
        return cuts

    def finish(self) -> str:
        """The end of the round: a held paragraph is judged and shown (or removed), then a quote still open is closed."""
        tail = self.release()
        if self.open_quote and not self.drop_turn:
            tail += _CLOSER_FOR.get(self.open_quote, '"')  # ORW-1370: after the released paragraph, never in place of it
            self.repaired += 1
        self.open_quote = None
        return tail


def quote_open_at_end(text: str) -> bool:
    """True when the last paragraph of `text` ends inside an open double quote (the seam's own reading, so a close emitted by another path is seen)."""
    seam = TurnSeam()
    seam._sweep((text or "").rsplit("\n", 1)[-1])
    return seam.open_quote is not None


def wellformed(text: str) -> str:
    """The seam over one whole text (a stored reply, an offline replay): no residue lines, no speaker-less quote lines, balanced quote marks."""
    if not text:
        return text
    seam = TurnSeam(strict_residue=True)
    return seam.feed(text, text) + seam.finish()


def malformed(text: str) -> List[str]:
    """Which defects a text shows: 'headless' (a paragraph that starts with a blank), 'bare_quote' (an untagged line that opens with a quote and names no speaker), 'unbalanced'
    (a paragraph whose quote marks do not pair). Pure; the offline count and the tests use it."""
    kinds = []
    paras = [p for p in (text or "").split("\n") if p.strip()]
    if any(p[0] in " \t" for p in paras):
        kinds.append("headless")
    if any(not TAG_RE.search(p) and p.lstrip()[:1] in ('"', "“") and not TurnSeam._narrated(p.lstrip()) for p in paras):
        kinds.append("bare_quote")
    if any(_INCH_MARK.sub(r"\1", p).count('"') % 2 == 1 or p.count("“") != p.count("”") for p in paras):
        kinds.append("unbalanced")
    return kinds

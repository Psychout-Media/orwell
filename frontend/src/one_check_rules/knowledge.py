"""One check, slice S10 (ORW-1249): the knowledge wall as a rule of the one check. COUNT mode, fact kind `knowledge` (content-free: no key, no value, never the sealed text).

`knowledge-wall`: a sentence that puts sealed content in a houseguest's mouth, a fact whose holders exclude the houseguest staged voicing it (`chat_helpers._sentence_leaks_sealed`). The facts are the
wall's own per-game manifest as it last read it (`_KW_SEALED_CACHE`, Vault-free: the player's own knowledge and the holder names); the speakers are the active roster from the board built from the
check's snapshot. No read of its own: with no manifest in memory there is nothing to count.

The wall itself does NOT defer to the check in this slice, even once the rule is promoted: it reads the manifest fresh each turn and a missed leak is a Vault-Wall failure, so it keeps cutting until the
manifest is part of the check's one read. Retiring the cut is S13 (ORW-1306, TC-4.7).

The other two S10 rules (count mode, same content-free kind) call the replacing screens in report mode, so nothing is counted, logged or replaced:
- `invented-confession`: a houseguest voicing a first-person confession with no engine disclosure this turn (N-17, `screen_invented_confession`).
- `tell-faithfulness`: a present houseguest's carriage narrated as the opposite of the engine's tell (A50, `screen_tell_faithfulness`).
Both read only what the turn already holds in memory (the disclosure flag, the tells); their screens still replace until S13."""
from __future__ import annotations

from src import one_check

RULE = "knowledge-wall"
CONFESSION = "invented-confession"
TELL = "tell-faithfulness"
RULES = (RULE, CONFESSION, TELL)


def knowledge_hits(text, snap, ctx):
    from routes import chat_helpers as ch
    from src.one_check_rules.outcome import _sentences
    from src.one_check_rules.scene import live_signature
    cached = ch._KW_SEALED_CACHE.get(ch._kw_key(ctx.owner))
    facts = cached[1] if cached else []
    if not facts:
        return []
    norm = ch._kw_content_norm(text or "")
    if not any(sig and sig in norm for f in facts for sig in f.get("signatures") or []):
        return []
    live = live_signature(snap) or {}
    names = [str(n).strip() for n in (live.get("activeNames") or []) if str(n).strip()]
    if not names:
        return []
    out = []
    for n, off, s in _sentences(text):
        try:
            if ch._sentence_leaks_sealed(s, facts, names):
                out.append(one_check.Hit(n, (off, off + len(s)), s.strip(), source=("house",)))
        except Exception:  # failsoft-ok: a rule that cannot judge a sentence counts nothing for it
            continue
    return out


def _replaced_hits(text, ops):
    out, start = [], 0
    for n, (old, _new) in enumerate(ops or (), 1):
        old = (old or "").strip()
        at = text.find(old, start) if old else -1
        if at < 0:
            continue
        start = at + len(old)
        out.append(one_check.Hit(n, (at, at + len(old)), old, source=()))
    return out


def confession_hits(text, snap, ctx):
    """A first-person confession put in a houseguest's mouth with no engine disclosure this turn (the N-17 screen, report mode: nothing counted or logged). The player's own words never count."""
    from routes import chat_helpers as ch
    if not (text or "").strip():
        return []
    return _replaced_hits(text, ch.screen_invented_confession(ctx.owner, text, getattr(ctx, "player_msg", "") or None, report=True)[1])


def tell_hits(text, snap, ctx):
    """A present houseguest's carriage narrated as the opposite of the engine's tell this turn (the A50 screen, report mode)."""
    from routes import chat_helpers as ch
    if not (text or "").strip():
        return []
    return _replaced_hits(text, ch.screen_tell_faithfulness(ctx.owner, text, report=True)[1])


def register() -> None:
    one_check.register_rule(RULE, "knowledge", knowledge_hits, mode=one_check.MODE_COUNT)
    one_check.register_rule(CONFESSION, "knowledge", confession_hits, mode=one_check.MODE_COUNT)
    one_check.register_rule(TELL, "knowledge", tell_hits, mode=one_check.MODE_COUNT)

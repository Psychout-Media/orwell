"""One check, slice S10 (ORW-1249): the knowledge wall as a rule of the one check. COUNT mode, fact kind `knowledge` (content-free: no key, no value, never the sealed text).

`knowledge-wall`: a sentence that puts sealed content in a houseguest's mouth, a fact whose holders exclude the houseguest staged voicing it (`chat_helpers._sentence_leaks_sealed`). The facts are the
wall's own per-game manifest as it last read it (`_KW_SEALED_CACHE`, Vault-free: the player's own knowledge and the holder names); the speakers are the active roster from the board built from the
check's snapshot. No read of its own: with no manifest in memory there is nothing to count.

The wall itself does NOT defer to the check in this slice, even once the rule is promoted: it reads the manifest fresh each turn and a missed leak is a Vault-Wall failure, so it keeps cutting until the
manifest is part of the check's one read. Retiring the cut is S13 (ORW-1306, TC-4.7)."""
from __future__ import annotations

from src import one_check

RULE = "knowledge-wall"
RULES = (RULE,)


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


def register() -> None:
    one_check.register_rule(RULE, "knowledge", knowledge_hits, mode=one_check.MODE_COUNT)

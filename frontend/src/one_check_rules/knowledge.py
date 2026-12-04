"""One check, slice S10 (ORW-1249): the knowledge wall as a rule of the one check. COUNT mode, fact kind `knowledge` (content-free: no key, no value, never the sealed text).

`knowledge-wall`: a sentence that puts sealed content in a houseguest's mouth, a fact whose holders exclude the houseguest staged voicing it (`chat_helpers._sentence_leaks_sealed`). The facts are the
wall's own per-game manifest as it last read it (`_KW_SEALED_CACHE`, Vault-free: the player's own knowledge and the holder names); the speakers are the active roster from the board built from the
check's snapshot. No read of its own: with no manifest in memory there is nothing to count.

The manifest is part of the check's one read: a side read (`one_check.register_side_reader`) fetches it once per check, alongside the state read, through the wall's own fetch (TTL-cached, fail-closed,
keep-last-good). The speakers are the union of the snapshot's roster and the wall's own (`_kw_active_names`), so the rule never sees fewer houseguests than the wall would.
Once the rule is promoted, the wall defers to the check while the check judges the reply (a leak is then a finding: one rewrite, re-checked, else the plain line), and the rule FAILS CLOSED
(`one_check.FAIL_CLOSED_RULES`): with no manifest at all (the read failed and nothing was ever read) it raises, and a check in which it raised cannot pass. In count mode the wall still cuts.
Retiring the cut entirely is S13 (ORW-1306, TC-4.7).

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


SIDE = "sealed"


class ManifestUnreadable(RuntimeError):
    """The sealed manifest could not be read this check and nothing was ever read before: the rule cannot judge, and fails closed."""


def _manifest(ctx) -> list:
    """The sealed manifest for this check: the side read's answer; on a failed side read the wall's last good manifest; with neither, ManifestUnreadable. A context that ran no side read
    (a test reader) uses the wall's cache as it stands, empty when there is none."""
    from routes import chat_helpers as ch
    side = getattr(ctx, "side", None) or {}
    if SIDE in side and side[SIDE] is not None:
        return list(side[SIDE] or [])
    cached = ch._KW_SEALED_CACHE.get(ch._kw_key(ctx.owner))
    if cached:
        return list(cached[1] or [])
    if SIDE in side:
        raise ManifestUnreadable()
    return []


async def _read_manifest(owner):
    from routes import chat_helpers as ch
    return await ch.fetch_sealed_from_house(owner)


def knowledge_hits(text, snap, ctx):
    from routes import chat_helpers as ch
    from src.one_check_rules.outcome import _sentences
    from src.one_check_rules.scene import live_signature
    facts = _manifest(ctx)
    if not facts:
        return []
    norm = ch._kw_content_norm(text or "")
    if not any(sig and sig in norm for f in facts for sig in f.get("signatures") or []):
        return []
    live = live_signature(snap) or {}
    names = list(dict.fromkeys([str(n).strip() for n in (live.get("activeNames") or []) if str(n).strip()] + list(ch._kw_active_names(ctx.owner) or [])))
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
    one_check.register_side_reader(SIDE, _read_manifest)
    one_check.register_rule(RULE, "knowledge", knowledge_hits, mode=one_check.MODE_COUNT)
    one_check.register_rule(CONFESSION, "knowledge", confession_hits, mode=one_check.MODE_COUNT)
    one_check.register_rule(TELL, "knowledge", tell_hits, mode=one_check.MODE_COUNT)

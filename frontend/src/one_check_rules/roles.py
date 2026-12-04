"""One check, slice S8 (ORW-1249): role claims and the competition-repeat split, as rules of the one check. All COUNT mode; a promoted rule makes its guard leave the text to the check.

- `role-claim` (fact `outcome`): a title the game has not committed (a veto winner or holder, an HOH, a nominee, an evictee) or a finale, final two, verdict or winner announced before the
  engine committed it. Calls the role screen's pure cores (`role_claims.screen_role_units`, `finale_claims.strip_phantom_finale`) against the board built from the check's one snapshot,
  with a fresh carry (no read, no ledger line, no re-ground). The role screen's carry across chunks of one reply is not needed here: the check reads the whole reply at once.
- `comp-repeat-fact` (fact `outcome`): a competition exit the house was already told, or the player's own fall acted out (the game reports it). Calls `orwell_comp_repeat.check_hits`.
- `comp-repeat-verbatim` (fact `result`, count only): a sentence repeated from the last five replies. A repeat is not a wrong fact, so it is counted and never promoted to a finding by this
  slice; it stays a cut until S13 (ORW-1306) decides how repetition is handled.

"Narrowed" in the plan: the role predicate is promoted only after its labelled precision reaches 90%; until then it counts, with the guard cutting as before."""
from __future__ import annotations

from src import one_check

ROLE = "role-claim"
COMP_FACT = "comp-repeat-fact"
COMP_VERBATIM = "comp-repeat-verbatim"
RULES = (ROLE, COMP_FACT, COMP_VERBATIM)


def _hits_for(text: str, units, source) -> "list":
    out, start = [], 0
    for n, u in enumerate(units, 1):
        u = (u or "").strip()
        if not u:
            continue
        at = text.find(u, start)
        if at < 0:
            at = text.find(u)
        if at < 0:
            continue
        start = at + len(u)
        out.append(one_check.Hit(n, (at, at + len(u)), u, source=source))
    return out


def role_hits(text, snap, ctx):
    from src import finale_claims, role_claims
    from src.one_check_rules.scene import live_signature
    live = live_signature(snap)
    if not live or not (text or "").strip():
        return []
    units = []
    if finale_claims.has_finale_cue(text):
        _kept, fin = finale_claims.strip_phantom_finale(text, live)
        units += list(fin or [])
    _kept, stripped, _carry = role_claims.screen_role_units(text, live, {"roles": set(), "ttl": 0})
    units += [u["unit"] for u in (stripped or []) if u.get("roles")]  # a unit with no role is the claim's own closing wrapper, reported only so the stored text mirrors the cut
    return _hits_for(text, units, ("ceremony", "eviction", "phase"))


def _comp(reasons):
    def fn(text, snap, ctx):
        from src import orwell_comp_repeat as cr
        drops = [s for r, s in cr.check_hits(ctx.owner, text or "") if r in reasons]
        return _hits_for(text, drops, ("competition",))
    return fn


def register() -> None:
    one_check.register_rule(ROLE, "outcome", role_hits, mode=one_check.MODE_COUNT)
    one_check.register_rule(COMP_FACT, "outcome", _comp(("told-exit", "player-fall")), mode=one_check.MODE_COUNT)
    one_check.register_rule(COMP_VERBATIM, "result", _comp(("verbatim",)), mode=one_check.MODE_COUNT)

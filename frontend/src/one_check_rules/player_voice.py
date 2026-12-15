"""One check, slice S11 (ORW-1249): the player-voice net as a rule of the one check. COUNT mode, fact kind `player-voice` (content-free: the correction says only that the reply spoke, acted
or decided for the player).

`player-voice`: a sentence that speaks, acts or decides for the player, or hands the player's own message to a houseguest as their speech. It calls the same detector the delivered-reply
counter uses (`player_voice_guard.spoken_for`, a fresh carry: the draft is judged whole) with the player's message the turn carries (`CheckContext.player_msg`). The only state it reads
is the snapshot's house list, the cast that decides who a name is; the counter (`agent_loop._count_spoken_for`) reads the same list from the cached game state. With no player message
there is nothing to judge. The guard's cut (`_player_voice_guard`) is unchanged; it retires with the others in S13 (ORW-1306)."""
from __future__ import annotations

from src import one_check

RULE = "player-voice"
RULES = (RULE,)


def player_voice_hits(text, snap, ctx):
    from src import player_voice_guard as pvg
    msg = getattr(ctx, "player_msg", "") or ""
    if not pvg.enabled():   # ORWELL_PLAYER_VOICE_GUARD=0 is the documented opt-out: the promoted rule honours it too
        return []
    if not msg.strip() or not (text or "").strip():
        return []
    # the houseguests the snapshot names are the real cast: they decide who a name in the reply is (the stream's capital-letter reading is only its fallback)
    cast = one_check._names(snap.get("house")) if isinstance(snap, dict) else None
    found = pvg.spoken_for(text, msg, pvg.PlayerVoiceState(), in_quote=False, cast=cast or None)
    out, start = [], 0
    for n, (_kind, sent) in enumerate(found or (), 1):
        sent = (sent or "").strip()
        at = text.find(sent, start) if sent else -1
        if at < 0:
            continue
        start = at + len(sent)
        out.append(one_check.Hit(n, (at, at + len(sent)), sent, source=()))
    return out


def register() -> None:
    one_check.register_rule(RULE, "player-voice", player_voice_hits, mode=one_check.MODE_COUNT)

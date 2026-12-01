"""ORW-1366 (class R5-4): drive one narrator round through the live game stream path, delta by delta.

The production loop (`agent_loop.agent_loop`, the `elif _scrub_active:` delta branch and the round's flush) is one inline async generator that needs an engine, so it cannot be called
whole from a unit test. This driver is a line-for-line port of the per-delta path with the production helpers imported and CALLED (not copied):

  tool_call_opener_index, _split_complete_sentences, _scrub_game_leak, _scrub_inline_planning_leak, _mirror_placeholder_cut, _mirror_wall_drop, _orphan_continuation_split,
  _replays_shown, _screen_reply_chunk (refusal + fourth-wall guards), _strip_leading_recital, _guard_stream_chunk (the asides, stray closers and dotted-time hold; its scene guard
  is replaced by a pass-through, see below), _turn_seam_apply / _turn_seam_release (the speaker-turn seam), _chunk_ended_in_drop, close_open_markup, _persisted_round_text, strip_tool_blocks, wellformed.

It CANNOT run what needs the engine or the game state: the scene breaker's board checks, the outcome guard, the headcount and comp-repeat walls, role claims, the knowledge and
presence walls, the confession and player-voice guards, the pre-display check and its redo. Without an owner those pass text through, so they are left out (the knowledge wall waits
40 seconds for an engine that is not there). Whatever they decide per chunk is not covered here.

`run_round(deltas)` returns what the player would be shown and what would be stored for the round."""
import asyncio

from src import agent_loop as al
from src import speaker_turns as st
from src.tool_parsing import strip_tool_blocks, tool_call_opener_index


async def _round(deltas, *, casting=False):
    round_response = ""
    game_buf = ""
    emitted = ""            # _round_emitted_text
    full = ""               # full_response
    visible_halted = opener_halted = opener_halt = False
    prev_dropped = False
    round_visible = False
    scene_broken = False
    round_replay = False
    turn_opened = False
    emitted_visible = False
    ooc_open = ""
    visible_emitted_len = 0
    seam = st.TurnSeam()
    shown = []

    async def emit_chunk(complete, *, flush):
        nonlocal emitted_visible, round_response, emitted, full, prev_dropped, round_visible, scene_broken, round_replay, visible_halted, ooc_open, turn_opened, game_buf
        clean = al._scrub_game_leak(complete, game=True)
        clean = al._scrub_inline_planning_leak(clean, reasoning_empty=True, at_bubble_start=not round_visible)
        round_response, complete = al._mirror_placeholder_cut(round_response, complete)
        round_response = al._mirror_wall_drop(round_response, complete, clean, split_pattern=r"(?<=[.!?\n;])")
        orphan, clean = al._orphan_continuation_split(clean, prev_dropped)
        if orphan:
            round_response = al._apply_mirror_ops(round_response, ((orphan, ""),))
        piece = ""
        if clean and not scene_broken and not round_visible and al._replays_shown(clean, full):
            scene_broken = round_replay = True
            visible_halted = True
            ooc_open = ""
            clean = ""
        if clean and not scene_broken:
            round_response, clean, _rf, turn_opened = al._screen_reply_chunk(None, 1, round_response, clean, emitted, complete, turn_opened)
            round_response, clean, _ = al._strip_leading_recital(None, 1, round_response, clean, emitted)
        if flush and round_replay:
            return
        if clean or (flush and ooc_open):
            guarded, ooc_open = await al._guard_stream_chunk(clean, None, ooc_open=ooc_open, scene_broken=scene_broken, emitted_visible=emitted_visible, cutaway_emitted=False, flush=flush)
            scene_broken = guarded.scene_broken
            text = guarded.text
            round_response = al._mirror_wall_drop(round_response, guarded.text, text)
            if not scene_broken:
                round_response = al._apply_mirror_ops(round_response, guarded.mirror_ops)
            text, round_response = al._turn_seam_apply(seam, clean, text or "", round_response, None)
            emitted += text or ""
            piece = text or ""
            if getattr(seam, "pending", None):
                round_visible = emitted_visible = True
            if text:
                full += text
                if text.strip():
                    round_visible = emitted_visible = True
                shown.append(text)
            if scene_broken:
                visible_halted = True
        prev_dropped = al._chunk_ended_in_drop(complete, piece) and getattr(seam, "pending", None) is None

    for delta in list(deltas) + [None]:  # None = the stream_end delta the loop adds (`_with_stream_end`)
        end = delta is None
        delta = delta or ""
        round_response += delta
        if not visible_halted and tool_call_opener_index(round_response) >= 0:
            visible_halted = opener_halted = opener_halt = True
            flush_ = round_response[:tool_call_opener_index(round_response)]
            comb = game_buf + delta
            ci = tool_call_opener_index(comb)
            game_buf = comb[:ci] if ci >= 0 else game_buf + flush_[visible_emitted_len:]
        if not visible_halted:
            game_buf += delta
            visible_emitted_len = len(round_response)
        complete, game_buf = al._split_complete_sentences(game_buf, release_number_dot=opener_halt or end)
        if complete:
            await emit_chunk(complete, flush=False)
        if visible_halted:
            if opener_halt and game_buf:
                oi = tool_call_opener_index(round_response)
                if oi >= len(game_buf) and round_response[:oi].endswith(game_buf):
                    round_response = round_response[:oi - len(game_buf)] + round_response[oi:]
            opener_halt = False
            game_buf = ""
    if game_buf:
        pre_tail = game_buf
        game_buf = ""
        await emit_chunk(pre_tail, flush=True)
    release = getattr(al, "_turn_seam_release", None)
    if release is not None:
        held, round_response = release(seam, round_response, None)
        if held:
            emitted += held
            full += held
            shown.append(held)
    tail = seam.finish()
    if tail and not scene_broken and emitted and st.quote_open_at_end(emitted):
        emitted += tail
        full += tail
        shown.append(tail)
    if scene_broken and emitted:
        close = al.close_open_markup(emitted)
        if close:
            emitted += close
            full += close
    store_src = round_response
    if opener_halted:
        oi = tool_call_opener_index(round_response)
        if oi >= 0:
            store_src = round_response[:oi]
    cleaned = strip_tool_blocks(store_src).strip()
    cleaned = al._persisted_round_text(cleaned, scene_broken=(scene_broken or al._SCENE_CUTAWAY_LINE in emitted), scrub_active=True, round_emitted=emitted)
    if cleaned and not casting:
        cleaned = st.wellformed(cleaned)
    return emitted, cleaned


async def _engine_free_scene(clean, owner, *, scene_broken, emitted_visible, cutaway_emitted, oc_report=False):
    """Stands in for `_emit_guarded_scene` only: its checks read the board (scene breaker, role claims, headcount, comp-repeat, outcome guard), and with no engine they would judge a clock
    word against an empty board. Everything else in `_guard_stream_chunk` (aside holding, stray closers, dotted-time hold) is the real code."""
    return al._GuardedScene(clean, scene_broken, cutaway_emitted)


def run_round(deltas, *, casting=False):
    """(shown text, stored text) for one round whose reply arrives as `deltas`. `casting=True` is the framed pre-game turn (the stored round is not passed through `wellformed`, as in the loop)."""
    real = al._emit_guarded_scene
    al._emit_guarded_scene = _engine_free_scene
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(_round(list(deltas), casting=casting))
    finally:
        loop.close()
        al._emit_guarded_scene = real

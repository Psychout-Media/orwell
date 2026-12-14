"""ORW-1248 (turn contract step 3, slice 1: moves). The reading call proposes the player's move and the engine disposes it; the narrator's after-the-reply move belt is gone, so nothing
re-reads the story for a walk the player never made. The houseguests' own moves (`_auto_move_npc`) are a later slice and stay."""
import inspect

from src import agent_gates, agent_loop


def test_the_after_reply_player_move_belt_is_gone():
    assert not hasattr(agent_loop, "_auto_move_player")
    assert not hasattr(agent_gates, "want_move")


def test_the_turn_loop_no_longer_runs_a_player_move_belt():
    src = inspect.getsource(agent_loop)
    assert '_note_belt(owner, "auto-move-player")' not in src
    assert "_want_move" not in src
    assert hasattr(agent_loop, "_auto_move_npc"), "the houseguests' move belt stays until its own slice"


def test_the_belt_registry_does_not_list_the_player_move_belt():
    names = [g.name for g in agent_loop._overseer_debug_live_verdicts(model_tools=set(), advance_nudges=0, record_nudges=0, deal_nudges=0, npc_move_nudges=0, premiere_marks=0)]
    assert "_auto_move_player" not in names and "_auto_move_npc" in names

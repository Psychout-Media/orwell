"""ORW-1248 (turn contract step 3, slice 2: calls). A private word or a call-over is read by the reading call and disposed by the engine (the pre-narrator `askToTalkAlone` commits in
`orwell_player_move`); the after-reply belt that read the finished story for an agreement and called the lever itself is gone."""
import inspect

from src import agent_loop


def test_the_after_reply_talk_alone_belt_is_gone():
    assert not hasattr(agent_loop, "_auto_talk_alone")
    assert not hasattr(agent_loop, "_TALK_ALONE_RE")
    src = inspect.getsource(agent_loop)
    assert '"auto-talk-alone"' not in src and "_want_talk" not in src and "_turn_talk_nudges" not in src

"""ORW-860 (kept pieces after ORW-1248 slice 3): the pre-filter that reads the player's own typed words for a commitment, and the detector for a recordInteraction call that already carried a promise. The after-reply back-fill that used them is gone; the engine disposes the player's promise from the reading."""
import importlib
import json

al = importlib.import_module("src.agent_loop")


def test_commit_prefilter_reads_the_players_own_typed_words():
    assert al._player_message_commits("You're safe with me this week, I promise.")
    assert al._player_message_commits("I won't put you up.")
    assert not al._player_message_commits("What do you think of the kitchen?")
    assert not al._player_message_commits("")
    assert not al._player_message_commits(None)




def test_model_carried_detection_reads_the_recordinteraction_args():
    ev = lambda cmd, code=0: {"tool": "recordInteraction", "command": json.dumps(cmd), "exit_code": code}  # noqa: E731
    assert not al._model_recorded_a_promise([ev({"content": "x", "withIds": ["npc:1"]})])
    assert al._model_recorded_a_promise([ev({"content": "x", "assurance": {"kind": "safe"}})])
    assert al._model_recorded_a_promise([ev({"content": "x", "promise": {"what": "no-nominate"}})])
    assert not al._model_recorded_a_promise([ev({"content": "x", "assurance": {"kind": "safe"}}, code=1)])  # a refused record wrote nothing
    assert not al._model_recorded_a_promise([{"tool": "advanceGame", "command": "{}"}])



"""ORW-860 (kept piece after ORW-1248 slice 3 and ORW-899 slice 2): the detector for a recordInteraction call that already carried a promise. The after-reply back-fill that used them is gone; the engine disposes the player's promise from the reading."""
import importlib
import json

al = importlib.import_module("src.agent_loop")


def test_the_word_pre_filter_is_gone_the_engine_rule_decides():
    """ORW-899 slice 2: no regex of commitment words stands between the player's message and the promise path; the reading's typed promise and the engine's own rule decide."""
    assert not hasattr(al, "_PROMISE_COMMIT_RE") and not hasattr(al, "_player_message_commits")


def test_model_carried_detection_reads_the_recordinteraction_args():
    ev = lambda cmd, code=0: {"tool": "recordInteraction", "command": json.dumps(cmd), "exit_code": code}  # noqa: E731
    assert not al._model_recorded_a_promise([ev({"content": "x", "withIds": ["npc:1"]})])
    assert al._model_recorded_a_promise([ev({"content": "x", "assurance": {"kind": "safe"}})])
    assert al._model_recorded_a_promise([ev({"content": "x", "promise": {"what": "no-nominate"}})])
    assert not al._model_recorded_a_promise([ev({"content": "x", "assurance": {"kind": "safe"}}, code=1)])  # a refused record wrote nothing
    assert not al._model_recorded_a_promise([{"tool": "advanceGame", "command": "{}"}])



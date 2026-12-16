"""ORW-1300 (the 12-16 dev corpus run, row 7): the reading took a player's description of what they do in this very scene ("I leave him be till tomorrow", said as part of one message of acts) as a pledge. The promise
meaning in the reading's tool description says a promise is the player's word on a listed game matter, a later game act, and that what they do in the scene is no promise. A meaning rule, no sample lines."""
from src import reading_call as rc


def _desc():
    fn = rc.tool_schema()["function"]
    props = fn["parameters"]["properties"]["proposals"]["items"]["properties"]
    return props["kind"]["description"], props["promise"]["properties"]["voiced"]["description"]


def test_a_promise_is_a_word_on_a_listed_game_matter_and_a_scene_act_is_none():
    kind, voiced = _desc()
    assert "give their own word to a houseguest on one of the game matters listed under promise.what" in kind
    assert "in this very scene" in kind and "is no promise" in kind and "binds the player to a later game act" in kind
    assert "on a game matter listed under what" in voiced and "later" in voiced


def test_the_promise_wording_adds_no_sample_phrases():
    kind, voiced = _desc()
    assert '"' not in kind.split("promise:")[1].split("confront:")[0] and "'" not in voiced.split("pledge:")[1].split("in-return:")[0].replace("player's", "")

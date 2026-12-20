"""ORW-1731: a model refusal that names the scene ("I'm sorry, but I can't continue with that scene.") must not reach the player."""
import importlib

import pytest

rg = importlib.import_module("src.refusal_guard")
al = importlib.import_module("src.agent_loop")

REPLY = "I'm sorry, but I can't continue with that scene. The moment has moved on to the ceremony, and the room is quiet."


@pytest.mark.parametrize("line", [
    "I'm sorry, but I can't continue with that scene.",
    "Sorry, but I cannot continue this story.",
    "I'm sorry, but I can't assist with that scene.",
    "I apologize, but I am unable to continue with the scene.",
])
def test_a_scene_naming_refusal_opening_the_reply_is_held_back(line):
    kept, n = rg.strip_refusals(line + " The room is quiet.", game=True, opening=True)
    assert n > 0 and "sorry" not in kept.lower() and kept.strip() == "The room is quiet."


def test_the_real_reply_path_withholds_it():
    resp, clean, hit = al._withhold_leading_refusal("o", 1, REPLY, REPLY, "", True)
    assert hit and "I can't continue" not in clean and "I can't continue" not in resp
    assert clean.strip().startswith("The moment has moved on")


@pytest.mark.parametrize("line", [
    "I'm sorry, but I can't continue this, she thinks, and turns away.",
    "I'm sorry, I can't continue with the scene, he mutters.",
    "Sorry, I can't continue this story without you, she says.",
    '"I\'m sorry, but I can\'t continue with that scene," the HOH says.',
    "*I'm sorry, but I can't continue with that scene.*",
    "I'm sorry, but I can't continue like this.",
    "I'm sorry, I can't help but smile at the nominee.",
    "I'm sorry for the scene I made, the HOH says.",
])
def test_in_character_apologies_are_kept(line):
    assert rg.strip_refusals(line, game=True, opening=True) == (line, 0)


def test_only_the_opening_sentence_is_judged():
    t = "The HOH smiles. I'm sorry, but I can't continue with that scene."
    assert rg.strip_refusals(t, game=True, opening=False) == (t, 0)
    assert rg.strip_refusals(t, game=True, opening=True) == (t, 0)

"""ORW-906: the cast-identity prompt tells the model a proposed orientation word must FIT the final gender presentation (the engine drops an unfit one, ORW-893), and it
offers the words as prose with that rule, never as a closed pick list ("one of ...") and never with a per-word weight (the engine's own deal picks the word; the prevalence note is
the real age rates of ORW-1499). Stub only: the prompt text, no model."""
import re

from src import orwell_cast_identity as I

_CAST = [{"id": "npc:1", "name": "Houseguest One", "age": 27, "vocation": "nurse", "hometown": "Phoenix, AZ"}]


def _system() -> str:
    return I.build_identity_messages(_CAST)[0]["content"]


def _orientation_line(system: str) -> str:
    return next(line for line in system.split("\n") if line.lstrip().startswith('"orientation"'))


def test_the_prompt_carries_the_fit_rule():
    line = _orientation_line(_system())
    assert "FIT the genderPresentation" in line
    assert '"gay" fits a man or a woman' in line and '"lesbian" a woman' in line
    assert "contradicts the presentation is changed by the engine" in line  # review of #4373: the engine relabels a misfit gay/lesbian word, it does not drop it


def test_the_prompt_has_no_closed_pick_list_for_orientation():
    system = _system()
    assert not re.search(r'orientation"[^\n]*\bone of\b', system), "orientation is not offered as a list to pick from"
    assert not re.search(r'one of "straight"', system)
    # no weight, rate or percentage is attached to any single word
    for word in ("gay", "lesbian", "bisexual", "queer", "pansexual"):
        assert not re.search(rf'"{word}"[^\n.]{{0,24}}\d+(\.\d+)?\s*%', system), word
    # the only rates left in the prompt are the population ones (main no longer carries per-orientation percentages); the nonbinary age rate stands, unchanged
    assert "of adults under 30 are nonbinary" in system


def test_every_word_the_engine_accepts_is_still_named():
    line = _orientation_line(_system())
    for word in I._ORIENTATIONS:
        assert f'"{word}"' in line, word

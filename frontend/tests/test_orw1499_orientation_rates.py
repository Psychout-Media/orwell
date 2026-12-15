"""ORW-1499: the identity prompt quotes the real LGBTQ+ rates by age (Gallup, 2025) that the engine's orientation roll uses,
and the prompt's numbers are the engine's own constants (src/engine/diversityConstants.ts is the authority)."""
import pathlib
import re

from src import orwell_cast_identity as I

_CAST = [
    {"id": "npc:1", "name": "Houseguest One", "age": 27, "vocation": "nurse", "hometown": "Phoenix, AZ"},
    {"id": "npc:2", "name": "Houseguest Two", "age": 52, "vocation": "contractor", "hometown": "Tampa, FL"},
]

_ENGINE_CONSTANTS = pathlib.Path(__file__).resolve().parents[2] / "src" / "engine" / "diversityConstants.ts"


def _engine_rate(name: str) -> float:
    m = re.search(rf"export const {name} = ([0-9.]+);", _ENGINE_CONSTANTS.read_text(encoding="utf-8"))
    assert m, name
    return float(m.group(1))


def test_prompt_quotes_the_rates_by_age():
    system = I.build_identity_messages(_CAST)[0]["content"]
    assert "Gallup" in system
    assert "9% of adults overall are LGBTQ+" in system
    assert "23% of adults under 30" in system
    assert "10% at ages 30 to 49" in system
    assert "3% or less at 50 and older" in system
    assert "accepted only for a houseguest the roll allows" in system
    # the old vague steer, which gave the model no number to work from, is gone
    assert "skews a bit queerer" not in system


def test_prompt_rates_are_the_engine_constants():
    assert I._LGBTQ_PCT_UNDER_30 / 100 == _engine_rate("LGBTQ_RATE_UNDER_30")
    assert I._LGBTQ_PCT_30_TO_49 / 100 == _engine_rate("LGBTQ_RATE_30_TO_49")
    assert I._LGBTQ_PCT_50_PLUS_UPPER_BOUND / 100 == _engine_rate("LGBTQ_RATE_50_PLUS_UPPER_BOUND")


def test_prompt_names_nothing_about_the_player():
    user = I.build_identity_messages(_CAST)[1]["content"]
    assert "player" not in user.lower()

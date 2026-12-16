"""ORW-906: the cast-identity prompt states the real orientation rates by age and the fit rule, and never steers a count or restates a closed list of words as a pick (ORW-1499: the engine's roll by age decides)."""
import importlib
import re

ci = importlib.import_module("src.orwell_cast_identity")


def test_prompt_quotes_rates_and_fit_rule_without_a_count_target():
    s = ci._SYSTEM
    assert "23%" in s and "10%" in s and "3%" in s  # the real rates by age
    assert "FIT the genderPresentation" in s  # the fit rule stays
    assert not re.search(r"about \d+ or \d+ houseguests", s)  # no count target (an allowance reads as a target)
    assert "your word (gay" not in s  # the closed list is not repeated as a pick
    assert "accepted only for a houseguest the roll allows" in s  # the engine's roll decides

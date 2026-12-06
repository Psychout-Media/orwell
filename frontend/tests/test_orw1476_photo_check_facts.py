"""ORW-1476: the photo check is given the signature and the pose as facts ONLY where the prompt actually asked for them. Today the photo prompt never carries the
signature (buildPortraitPrompt sends only the dealt moment), so the check must not invent one: a fact about something the image model was never asked for would
fail good photos. The turned-on half is written and a strict xfail (a skip would break the A41 skip ceiling of 0) until the photo lane (PR 3820, ORW-1456) lets the prompt carry the sentence; the exact change is on ORW-1476."""
import pytest

from src import orwell_portrait_check as C

_DEALT = ("A plain, honest portrait of a local resident. The subject is a 34-year-old man with fair skin. Hair: short and combed. Wearing grey tee, dark jeans, in their own "
          "everyday clothes. Setting: a back garden. Light: flat overcast daylight. The moment: a sly smirk, eyes on the lens. Framing, the same for the whole series: a half-length portrait.")


def test_a_prompt_that_never_asked_for_a_signature_gives_the_check_no_signature_fact():
    facts = C.facts_from_prompt(_DEALT)
    assert "signature" not in facts and "Signature" not in C.facts_block(facts)
    assert facts["moment"].startswith("a sly smirk")  # the pose the prompt did ask for (the dealt moment) is already a fact


@pytest.mark.xfail(strict=True, reason="ORW-1476: waits for the photo lane to let the prompt carry 'Signature look: ...' behind a setting that is off; then facts_from_prompt reads that sentence")
def test_a_prompt_that_asked_for_the_signature_gives_the_check_the_signature_fact():
    prompt = _DEALT.replace(" Setting:", " Signature look: round wire glasses. Setting:")
    facts = C.facts_from_prompt(prompt)
    assert facts["signature"] == "round wire glasses"
    assert "Stated signature look (must be visible): round wire glasses" in C.facts_block(facts)

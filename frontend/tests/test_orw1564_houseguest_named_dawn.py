"""ORW-1564: a houseguest's name is not a time of day. Dev rehearsal 2026-12-08: at night, every sentence naming a cast member called Dawn was held as a daybreak claim."""
import asyncio

import pytest

from routes import chat_helpers as ch

NIGHT = {"clockLabel": "1:10am", "earlyMorning": True, "awake": ["Dawn Sample", "Other Person"], "asleep": ["Third Person"]}


def kept(sentence: str, status: dict = NIGHT) -> bool:
    return asyncio.run(ch.screen_streamed_house_awake("u-1564", sentence, status_in=dict(status), report=[]))


@pytest.mark.parametrize("sentence", ['"Dawn.', '@[Dawn Sample] — "Dawn Sample.', "Dawn raises a glass.", "Dawn Sample sits on the sofa arm."])
def test_a_sentence_naming_the_houseguest_is_kept(sentence):
    assert kept(sentence)


@pytest.mark.parametrize("sentence", ["The yard is grey at dawn.", "Daylight fills the kitchen around Dawn.", "Dawn watches the sunrise."])
def test_a_real_daybreak_claim_is_still_held(sentence):
    assert not kept(sentence)


def test_without_such_a_houseguest_the_word_is_still_a_claim():
    assert not kept("Dawn is here.", {**NIGHT, "awake": ["Other Person"]})

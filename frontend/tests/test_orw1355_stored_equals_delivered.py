"""ORW-1355: a completed game turn's stored reply equals the reply delivered. The plain-text "Gemma-style reasoning" heuristic of the chat extractor read a narrator paragraph that
opens with "They are ..." / "I can ..." / "The question ..." as reasoning and kept only the LAST line as the reply (the rest went to the hidden thinking). A game turn splits on
markup only (ORW-230). Roles only; invented lines."""
import pytest

from tests.test_orw230_think_markup_shapes import _ended, _stopped

_SPEAKERS = "\n\n".join(f"@[Speaker{i}] Line number {i} said out loud, with some words in it." for i in range(1, 7))


def _reply(opening):
    return opening + "\n\n" + _SPEAKERS


@pytest.mark.parametrize("opening", [
    "They are all gathered around the long table, and the room is quiet for a moment.",
    "I can see the whole room from here, the light low and warm on the couches.",
    "The question hangs in the air while the houseguests look at one another.",
    "I will not pretend the room is calm; it is not.",
    "The user interface of the old tablet glows on the counter.",
])
def test_a_completed_turn_is_stored_whole_whatever_its_first_paragraph_opens_with(opening):
    text = _reply(opening)
    content, md = _ended(text)
    assert content == text
    assert not md.get("thinking")


@pytest.mark.parametrize("opening", [
    "They are all gathered around the long table, and the room is quiet for a moment.",
    "I can see the whole room from here, the light low and warm on the couches.",
])
def test_a_stopped_turn_keeps_its_whole_text_too(opening):
    text = _reply(opening)
    content, md = _stopped(text)
    assert content == text
    assert not md.get("thinking")


def test_a_labelled_reasoning_preamble_is_still_split_from_the_narration():
    content, md = _ended("Thinking Process:\n\n1. Plan the beat.\n\n" + _reply("The room settles."))
    assert content == _reply("The room settles.")
    assert md["thinking"] == "1. Plan the beat."

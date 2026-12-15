"""ORW-735 (W2-7): a dropped sentence that opened a quote must not leave the closing quote of the same speech behind, wherever the speech ends. Roles only."""
import pytest

from tests.test_orw408_sentence_rewrite import _drive

pytestmark = [pytest.mark.usefixtures("non_game_text_routing", "engine_contradicts_zero_clock", "player_voice_count_only")]

T3 = "Rain taps the glass. A cup is set down. The kettle ticks. "


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    import src.settings as st
    monkeypatch.setenv("ORWELL_PREDISPLAY_REWRITE", "0")
    real = st.get_setting
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: True if k == "zero_clocks" else real(k, d))


def _round(monkeypatch, deltas):
    emitted, _cont, stored, _ = _drive(monkeypatch, rounds_scripts=[{"deltas": deltas}], redo="X", flag="0")
    return emitted.split("done.")[0].strip(), stored[0]


def test_a_speech_closer_in_a_later_chunk_goes_with_the_dropped_opener(monkeypatch):
    """The raw reply arrives in chunks: the sentence that opens the quote is dropped in one chunk, the rest of the same speech (and its closing quote) arrives in the next."""
    shown, stored = _round(monkeypatch, ['A beat. "It was 3 a.m. ', 'That is not a grudge. That is arithmetic."\n\nShe folds her arms. ' + T3])
    for text in (shown, stored):
        assert text.count('"') % 2 == 0, text
        assert "That is arithmetic." in text and "3 a.m." not in text, text

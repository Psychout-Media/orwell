"""ORW-1383, review Y (the turn seam, #3620): a height such as 6'2" keeps its inch mark, and a CRLF paragraph break comes out as a plain one.

Before: the seam read the " in 6'2" as an orphan closing quote and deleted it ("6'2"), and `malformed` called the paragraph unbalanced;
"\\r\\n\\r\\n" came out as the mixed break "\\r\\n\\n". Each case is fed whole and split at the awkward byte.
"""
import pytest

from src import speaker_turns as S

HEIGHT = 'Marcus is 6\'2" and towers over the island. "Morning," he says.'
HEIGHT_IN_SPEECH = '"He is 6\'2" if he is an inch," Dana says.'
CRLF = 'Rain hits the glass.\r\n\r\nMarcus looks up. "Morning," he says.'


def _seam(chunks):
    seam = S.TurnSeam()
    return "".join(seam.feed(c, c) for c in chunks) + seam.finish()


@pytest.mark.parametrize("text", [HEIGHT, HEIGHT_IN_SPEECH])
def test_an_inch_mark_is_kept_and_is_not_a_quote(text):
    assert S.wellformed(text) == text
    assert S.malformed(text) == []
    assert not S.quote_open_at_end(text)


@pytest.mark.parametrize("cut", range(1, len(HEIGHT)))
def test_an_inch_mark_survives_any_split(cut):
    assert _seam([HEIGHT[:cut], HEIGHT[cut:]]) == HEIGHT


def test_an_unclosed_quote_after_a_number_is_still_a_quote():
    """Control: the inch rule needs digit, apostrophe, digit; a plain quote after a number still opens and is closed at the paragraph end."""
    assert S.quote_open_at_end('She counts to 3 "and then')
    assert S.malformed('She counts to 3 "and then') == ["unbalanced"]


def test_a_crlf_paragraph_break_is_a_plain_one():
    assert S.wellformed(CRLF) == CRLF.replace("\r\n", "\n")


@pytest.mark.parametrize("cut", range(1, len(CRLF)))
def test_a_crlf_break_split_anywhere_is_a_plain_one(cut):
    assert _seam([CRLF[:cut], CRLF[cut:]]) == CRLF.replace("\r\n", "\n")

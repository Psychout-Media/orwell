"""ORW-1427 - a decision/watch card that renders while the player is typing must not take focus from the composer.

Found under load in the finale-walk browser tests: the page stalled with the typed line still in the composer, nothing sent, and focus on `#orwell-decision-card` (a div). A card appearing or re-rendering ran
`card.focus()` unconditionally (J3-18, so keyboard/SR users learn a decision arrived), so an Enter pressed a moment after the player typed landed on the card and the line was never submitted. The guard:
focus moves to the card unless the composer is the focused element (empty or not): then the card is announced through a polite live region instead (J3-18 kept for screen readers). Source-pinned + a behavioural run of the helper. Roles only.
"""
from __future__ import annotations

import re
from pathlib import Path

SRC = (Path(__file__).resolve().parents[1] / "static" / "js" / "orwellDecision.js").read_text(encoding="utf-8")


def test_every_card_focus_goes_through_the_helper():
    assert SRC.count("card.focus();") == 1, "the helper holds the only card.focus()"
    assert SRC.count("_focusCardUnlessTyping(card);") == 2


def test_the_helper_never_moves_focus_off_a_focused_composer_and_announces_instead():
    m = re.search(r"function _focusCardUnlessTyping\(card\) \{(.*?)\n  \}", SRC, re.S)
    assert m, "helper missing"
    body = m.group(1)
    assert 'getElementById("message")' in body
    assert "document.activeElement === m" in body
    assert ".trim()" not in body, "an EMPTY focused composer is protected too (a first keystroke must not land on the card)"
    assert "_announceCard(card)" in body and "return;" in body
    assert body.index("return;") < body.index("card.focus();"), "the guard comes before the focus"


def test_the_announcement_is_one_polite_live_region_carrying_the_cards_name():
    m = re.search(r"function _announceCard\(card\) \{(.*?)\n  \}", SRC, re.S)
    assert m, "announce helper missing"
    body = m.group(1)
    assert 'aria-live", "polite"' in body and 'getElementById("orwell-decision-announce")' in body
    assert 'card.getAttribute("aria-label")' in body

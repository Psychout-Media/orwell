"""ORW-1629: review follow-ups from the held reading / shadow / toast stack that were answered "real, not fixed in the label pass". Roles only; invented ids."""


def test_no_stitch_stands_the_premiere_opener_refire_down_on_the_casting_handoff_turn(monkeypatch):
    """The casting turn is not a game turn until the finalize lands and arms the hold, so the turn-start no-stitch switch is off for it; with the one check and no-stitch both on, the empty
    follow-up must still get no second generation (the held reply gets the plain line)."""
    from src import settings as st
    from tests.test_premiere_opener_refire import _drive_finalize_turn
    real = st.get_setting
    vals = {"game_one_check": True, "game_one_check_no_stitch": True}
    monkeypatch.setattr(st, "get_setting", lambda k, d=None: vals[k] if k in vals else real(k, d))
    _chunks, msg_snapshots, tool_calls = _drive_finalize_turn(
        monkeypatch,
        rounds=[("__TEXT_TOOL__", "Not quite. You gave me the what, not the how.", "updateCasting"), "__CREATE__", "",
                "You step through the front door into the roar of the house."])
    assert tool_calls == ["updateCasting", "createCharacter"]
    assert len(msg_snapshots) == 3, "no refire round: the empty follow-up ends the turn"

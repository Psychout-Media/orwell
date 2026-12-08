"""ORW-1558: a speaker line for someone who is not in the game's cast never reaches the player.

On a premiere turn with nobody due to arrive the narrator made a houseguest up and spoke as them. Real `stream_agent_loop`, stubbed narrator rounds (the test_orw408 harness), made-up fixture people."""
import asyncio
import importlib

import pytest

pytestmark = [pytest.mark.usefixtures("non_game_text_routing"), pytest.mark.usefixtures("zero_clocks_off")]

t408 = importlib.import_module("test_orw408_sentence_rewrite")
ledger = importlib.import_module("src.orwell_sync_ledger")
cs = importlib.import_module("src.cast_speaker_guard")
ch = importlib.import_module("routes.chat_helpers")
oe = importlib.import_module("src.orwell_engine")

OWNER = "orw1558"
CAST = ["Ana Reed", 'Beau "Tank" Lane', "Cy Moss"]
PLAYER = "Dee Park"
DOOR = "The front door stays shut for now."
INVENTED = '@[Zed Quill] — "Hey. I sell boats." He drops his bag.'
AFTER = "The room is quiet."


@pytest.fixture(autouse=True)
def _engine(monkeypatch):
    monkeypatch.setenv("ORWELL_PREDISPLAY_REWRITE", "0")

    async def pipeline_cast(user=None, timeout=None):
        # nobody has walked in: the full cast comes from the pipeline read, never from the met-only board
        return {"started": True, "total": len(CAST), "unarrivedCount": len(CAST), "house": [{"name": n} for n in CAST]}

    async def game_state(user=None, timeout=None):
        return {"started": True, "player": {"name": PLAYER}, "house": []}
    monkeypatch.setattr(oe, "pipeline_cast", pipeline_cast)
    monkeypatch.setattr(oe, "get_game_state", game_state)
    queued = []
    monkeypatch.setattr(ch, "note_unknown_speakers", lambda user, who: queued.extend(who))
    ledger._PENDING_BELTS.clear()
    yield queued
    ledger._PENDING_BELTS.clear()


def _run(monkeypatch, deltas):
    return t408._drive(monkeypatch, rounds_scripts=[{"deltas": deltas}], state={"asleep": []}, owner=OWNER)


@pytest.mark.parametrize("line", [INVENTED, 'Zed Quill — "Hey. I sell boats." He drops his bag.'])
def test_an_invented_houseguests_line_is_never_shown_or_stored(monkeypatch, _engine, line):
    emitted, _c, stored, _n = _run(monkeypatch, [DOOR + "\n\n", line + "\n\n", AFTER])
    for text in [emitted, *stored]:
        assert "Zed" not in text and "boats" not in text and "his bag" not in text, text
        assert DOOR in text and AFTER in text, text
    assert _engine == ["Zed Quill"]
    assert ledger.get_belt_totals(OWNER).get("unknown-speaker-withheld") == 1


def test_a_line_split_across_chunks_goes_whole(monkeypatch):
    emitted, _c, stored, _n = _run(monkeypatch, ['@[Zed Quill] — "Hey there. ', "I sell boats. ", 'Big ones."\n\n', '@[Ana Reed] — "Hi."'])
    for text in [emitted, *stored]:
        assert "boats" not in text and "Big ones" not in text, text
        assert '@[Ana Reed] — "Hi."' in text, text


@pytest.mark.parametrize("line", [
    '@[Ana Reed] — "Hi."',
    '@[Beau] — "Hi."',
    '@[Beau Lane] — "Hi."',
    '@[Tank] — "Hi."',
    '@[Dee Park] — "Hi."',
    '@[Production] — "Houseguests, gather."',
    '@[The Host] — "Welcome."',
    '@[Big Brother] — "Houseguests."',
    '**Cy Moss** — "Hi."',
])
def test_the_cast_and_production_still_speak(monkeypatch, _engine, line):
    emitted, _c, _s, _n = _run(monkeypatch, [line])
    assert line in emitted
    assert _engine == []


def test_an_unreadable_cast_removes_nothing(monkeypatch):
    async def boom(user=None, timeout=None):
        raise RuntimeError("engine away")
    monkeypatch.setattr(oe, "pipeline_cast", boom)
    emitted, _c, _s, _n = _run(monkeypatch, [INVENTED])
    assert "I sell boats" in emitted


def test_the_season_producer_may_speak(monkeypatch):
    monkeypatch.setitem(ch._LAST_FRAMED_PRODUCER_NAME, OWNER, "Robin")
    assert "Robin" in asyncio.run(cs.cast_names(OWNER))


@pytest.mark.parametrize("line", [
    "Week One — the house is loud.",
    'As Cy — "wait" — turns, the door opens.',
    'She reads the card: "Welcome."',
])
def test_ordinary_narration_is_not_a_speaker_head(line):
    name = cs.head_name(line)
    assert name is None or cs.is_known(name, CAST)

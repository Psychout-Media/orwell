"""ORW-1376: the scene circuit-breaker reports a CLAIM (a narrator-voice assertion of a game outcome about a named houseguest), not a WORD.

Ordinary sentences (figures of speech, non-game objects, true denials, conditions, memories, speech in any quote style) must not cut the scene in
any phase; true contradictions still must; what the old predicate matched and the new one does not is counted, with no text.
Invented names only.
"""
import asyncio
import importlib

import pytest

chat_helpers = importlib.import_module("routes.chat_helpers")
guard_cuts = importlib.import_module("src.guard_cuts")

_USER = "u-orw1376"
_NAMES = ["Ana Reed", "Bo Lane", "Cy Moss", "Dana Fox", "Kai Ford"]


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


@pytest.fixture(autouse=True)
def _clean():
    for d in (chat_helpers._LAST_BEAT_SIG, chat_helpers._DESYNC_REGROUND):
        d.pop(_USER, None)
    guard_cuts.reset_for_tests()
    yield
    for d in (chat_helpers._LAST_BEAT_SIG, chat_helpers._DESYNC_REGROUND):
        d.pop(_USER, None)


def _sig(phase, **over):
    base = {"week": 2, "phase": phase, "pending": None, "hoh": None, "hohName": None, "noms": [], "nomNames": [], "activeNames": list(_NAMES),
            "vetoHolder": None, "vetoHolderName": None, "vetoUsed": False, "playerIsHoh": False, "playerHasVeto": False,
            "evicted": 0, "evictedNames": [], "finished": False, "room": "kitchen", "present": [], "playerStatus": "active"}
    base.update(over)
    return base


def _verdict(monkeypatch, text, phase, **over):
    """The real breaker on a board where nothing has happened (the board equals the baseline)."""
    sig = _sig(phase, **over)
    chat_helpers._LAST_BEAT_SIG[_USER] = dict(sig)

    async def fake_capture(user=None):
        return dict(sig)
    monkeypatch.setattr(chat_helpers, "_capture_beat_signature", fake_capture)
    chat_helpers._DESYNC_REGROUND.pop(_USER, None)
    d = _run(chat_helpers.screen_streamed_scene_break(_USER, text))
    rw = chat_helpers.take_scene_rewrite(_USER)  # a rewrite (only the flagged sentence dropped) is the breaker acting too
    return d if d is not None else rw


PHASES = ("premiere", "hoh", "nominations", "veto", "eviction")

ORDINARY = [
    "Ana Reed has been voted out of her mind with worry.",
    "Dana Fox has been voted out as the group's cook.",
    "Dana Fox remembers when Ana Reed was voted out of the book club.",
    "Kai Ford is voted out of the kitchen by the others, laughing.",
    "Kai Ford has been evicted from the bathroom by Bo Lane.",
    "Ana Reed gets evicted from the couch by Bo Lane.",
    "Ana Reed was nominated for the cleanup crew.",
    "Cy Moss: 'Kai Ford was evicted last year on that other show.'",
    "Cy Moss says, 'Ana Reed has been voted out.'",
    "Cy Moss says, ‘Ana Reed has been voted out.’",
    'Cy Moss says, "Ana Reed has been voted out."',
    "Cy Moss: Ana Reed has been voted out of the house.",
    "She has been voted out of every alliance she tried to join.",
    "Last season someone was voted out for less.",
    "Back home Ana Reed was once voted out of the choir.",
    "Nobody has been voted out yet, Dana Fox reminds them.",
    "No one was evicted, Dana Fox says.",
    "Ana Reed has not been evicted.",
    "If Kai Ford is voted out tonight, the plan dies.",
    "Dana Fox wonders whether Ana Reed will be evicted.",
    "Has Ana Reed been voted out?",
    "Ana Reed would be evicted if the vote swung.",
    "Ana Reed fears she will be voted out.",
    "Ana Reed wants to get Kai Ford evicted by Friday.",
    "The nominees are tonight's cooks, Dana Fox jokes.",
    "Cy Moss wins HOH! he jokes, mimicking the host.",
    "Dana Fox won the veto in her dreams, she says.",
    "The house votes nine to one on pizza toppings.",
    "The vote went five to four, Ana Reed recalls of last season.",
    # the shapes of the stored cuts (invented sentences): a competition's rule or progress, an idiom, a quoted denial that agrees with the board
    "The last one standing wins Head of Household.",
    "A voice over the speakers explains that the last one standing wins Head of Household.",
    "Kai Ford steps off the platform, muttering the same phrase again.",
    "Bo Lane drops out next, and Cy Moss is out.",
    "Dana Fox is going home after this, she says with a laugh at your remark.",
    "Ana Reed has the majority of the snacks.",
    "Cy Moss laughs at your remark.\nDana Fox: \"Please, it's in the bag. Ana Reed will be first up on the wall.\"",
    "Dana Fox: \"It's day two, nobody has been nominated or burned yet.\"",
    "\"It is day two,\" Dana Fox says. \"Nobody has been nominated or burned yet, so breathe.\"",
]


@pytest.mark.parametrize("phase", PHASES)
@pytest.mark.parametrize("text", ORDINARY)
def test_ordinary_sentence_does_not_cut_in_any_phase(monkeypatch, text, phase):
    assert _verdict(monkeypatch, text, phase) is None
    assert _verdict(monkeypatch, "They drift toward the pool.\n" + text + "\nThe music swells.", phase) is None


# (phase, sentence, board overrides): a named houseguest asserted to have a result the board does not hold
TRUE = [
    ("premiere", "Ana Reed has been voted out of the house.", {}),
    ("premiere", "Kai Ford was evicted from the house.", {}),
    ("premiere", "Bo Lane and Cy Moss were nominated for eviction.", {}),
    ("premiere", "Ana Reed has won Head of Household.", {}),
    ("hoh", "Ana Reed has won Head of Household.", {}),
    ("hoh", "Ana Reed was voted out of the house.", {}),
    ("hoh", "Dana Fox is evicted.", {}),
    ("nominations", "Kai Ford was evicted from the house.", {"noms": ["npc:1", "npc:2"], "nomNames": ["Ana Reed", "Bo Lane"]}),
    ("nominations", "Cy Moss and Dana Fox were nominated for eviction.", {"noms": ["npc:1", "npc:2"], "nomNames": ["Ana Reed", "Bo Lane"]}),
    ("veto", "Cy Moss was evicted from the house.", {"noms": ["npc:1", "npc:2"], "nomNames": ["Ana Reed", "Bo Lane"]}),
    ("veto", "Dana Fox uses the veto on Ana Reed.", {"noms": ["npc:1", "npc:2"], "nomNames": ["Ana Reed", "Bo Lane"]}),
    ("eviction", "The house votes nine to one to evict Dana Fox.", {}),
    ("eviction", "The vote ends five to four and Kai Ford is evicted from the house.", {}),
    ("eviction", "Bo Lane is voted out of the house by a vote of eight to one.", {}),
]


@pytest.mark.parametrize("phase,text,over", TRUE)
def test_true_contradiction_still_cuts(monkeypatch, phase, text, over):
    assert _verdict(monkeypatch, text, phase, **over) is not None, text


@pytest.mark.parametrize("phase,text,over", TRUE)
def test_true_contradiction_mid_paragraph_and_last_sentence(monkeypatch, phase, text, over):
    assert _verdict(monkeypatch, "Cy Moss laughs and stretches. " + text + " Everyone goes quiet.", phase, **over) is not None
    assert _verdict(monkeypatch, "Everyone goes quiet.\n\nThe lights dim. " + text, phase, **over) is not None


def test_true_contradiction_split_across_chunks(monkeypatch):
    """The claim lands in a later chunk of the stream: that chunk alone is judged and still cuts; the harmless first chunk does not."""
    assert _verdict(monkeypatch, "The room hushes as the lights flicker.", "premiere") is None
    assert _verdict(monkeypatch, " Ana Reed has been voted out of the house.", "premiere") is not None


def test_mixed_scene_cuts_on_the_true_claim_only(monkeypatch):
    text = "Nobody has been voted out yet, Dana Fox reminds them. Later Kai Ford has been voted out of the house."
    assert _verdict(monkeypatch, text, "hoh") is not None


def test_narrowed_matches_are_counted_without_text(monkeypatch):
    assert _verdict(monkeypatch, "Ana Reed has been voted out of her mind with worry.", "hoh") is None
    snap = guard_cuts.would_snapshot()
    assert snap.get("scene-breaker-narrowed", 0) >= 1
    assert all("Ana" not in k and "mind" not in k for k in snap)


def test_narrowed_rewrite_paths_keep_the_original_text(monkeypatch):
    """A sentence the narrowing set aside is never deleted by a rewrite path: the rewrite hands back every set-aside sentence verbatim."""
    keep = "Dana Fox has been voted out as the group's cook."
    sig = _sig("eviction", evicted=1, evictedNames=["Ana Reed"], evictionEvictee="npc:9", ballotCounts=[11, 2])
    chat_helpers._LAST_BEAT_SIG[_USER] = dict(sig)

    async def fake_capture(user=None):
        return dict(sig)
    monkeypatch.setattr(chat_helpers, "_capture_beat_signature", fake_capture)
    text = keep + " The house votes nine to one against Ana Reed. Goodbyes follow."
    d = _run(chat_helpers.screen_streamed_scene_break(_USER, text))
    rw = chat_helpers.take_scene_rewrite(_USER)
    assert d is None and rw is not None and keep in rw and "nine to one" not in rw


def test_narrow_function_is_pure_and_names_only():
    out, n = chat_helpers.narrow_scene_claims("Ana Reed has been voted out as the group's cook.", _NAMES)
    assert n == 1 and "voted out" not in out
    out2, n2 = chat_helpers.narrow_scene_claims("Ana Reed has been voted out of the house.", _NAMES)
    assert n2 == 0 and out2 == "Ana Reed has been voted out of the house."

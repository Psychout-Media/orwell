"""ORW-1783: `_mask_owned_places` rebuilt its regex per houseguest name per call (re compile held the event loop). It now compiles once per name, masking exactly as before.
Pure: no model. Roles only (synthetic tokens)."""
import importlib
import re

ch = importlib.import_module("routes.chat_helpers")


def _reference(text, name):
    """The pre-ORW-1783 implementation, copied verbatim."""
    return re.sub(rf"\b{re.escape(name)}(?:['’]s)\s+(?:{ch._PLACE_MODIFIER}\s+){{0,2}}(?:{ch._PLACE_OWNED_ALT})\b", " ", text or "", flags=re.IGNORECASE)


FIRSTS = ["Alba", "Brin", "Cade", "Dora", "Egan", "Fern", "Gale", "Hugo", "Iris", "Jude", "Kira", "Lars", "Mona", "Nils", "Opal"]
ROSTER15 = [f"{f} Zed{chr(97 + i)}" for i, f in enumerate(FIRSTS)] + FIRSTS
NARRATIONS = [
    "Alba's HOH room stands open. Brin's empty chair rocks. Cade's at the door.",
    "Dora Zedd's bedroom is dark and Egan's old tired bed creaks.",
    "Fern's kitchen smells of toast; Gale's sitting in his chair.",
    "Hugo's bag lies by Iris Zedi's pantry shelf.",
    "Kira Zedk's bathroom door swings. Lars's room, Mona's room, Nils's room.",
]


def test_warm_call_compiles_nothing_across_roster_and_narrations(monkeypatch):
    """Structural (ORW-1729): only a cache MISS reaches re's compiler; a warm pass over 30 names x 5 narrations asks it for nothing."""
    for n in ROSTER15:
        for t in NARRATIONS:
            ch._mask_owned_places(t, n)
    re.purge()  # the live loop thrashes re's own 512-entry cache with other patterns; our per-name cache must not depend on it
    calls = []
    import re._compiler as _rc
    real = _rc.compile
    monkeypatch.setattr(_rc, "compile", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    for n in ROSTER15:
        for t in NARRATIONS:
            ch._mask_owned_places(t, n)
    assert len(calls) == 0, f"{len(calls)} pattern compiles on a warm pass"


FIXTURES = [
    ("Bo's HOH room stands open.", "Bo"),
    ("Bo's empty chair rocks.", "Bo"),
    ("Bo's at the door and Bo's sitting in his chair.", "Bo"),
    ("Bo's big old chair, Bo's tired empty room, Bo's room.", "Bo"),
    ("BO'S ROOM and bo’s bed and Bo’s kitchen.", "Bo"),
    ("Bo's room. Cy's room. Bo's bed.", "Bo"),
    ("Bo Kay's room is quiet; Bo Kay's the one in the chair.", "Bo Kay"),
    ("O'Neil's room, O'Neil's bed.", "O'Neil"),
    ("D.J.'s room, DxJx's room.", "D.J."),
    ("A+B (C)'s room and A+B (C)'s bed", "A+B (C)"),
    ("Mary Ann's room; Mary Ann Lee's bed.", "Mary Ann"),
    ("xBo's room", "Bo"),
    ("", "Bo"),
    (None, "Bo"),
    ("Bo's room", ""),
]


def test_same_output_as_the_reference_on_a_varied_fixture_set():
    for text, name in FIXTURES:
        assert ch._mask_owned_places(text, name) == _reference(text, name), (text, name)
    for n in ROSTER15:
        for t in NARRATIONS:
            assert ch._mask_owned_places(t, n) == _reference(t, n)


def test_cache_is_bounded_and_keyed_by_name():
    ch._owned_place_pattern.cache_clear()
    ch._mask_owned_places("Bo's room", "Bo")
    ch._mask_owned_places("Bo's bed", "Bo")
    info = ch._owned_place_pattern.cache_info()
    assert info.misses == 1 and info.hits == 1 and info.maxsize is not None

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


# ---- the six sibling per-name patterns (stage / placement / contraction / body-part), same root cause ----

def _ref_stages_in_scene(narration, name):
    """The pre-ORW-1783 `_stages_in_scene`, copied verbatim."""
    n = re.escape(name)
    inanimate_pat = rf"\b{n}(?:['’]s)\s+(?:\w+\s+)?(?:{ch._INANIMATE_OWNED_ALT})\b"
    scanned = re.sub(inanimate_pat, " ", narration, flags=re.IGNORECASE)
    scanned = _reference(scanned, name)
    verb_pat = rf"\b{n}(?:['’]s)?\b(?:\s+\w+){{0,2}}\s+(?:{ch._VERB_ALT})\b"
    if re.search(verb_pat, scanned, re.IGNORECASE):
        return True
    quote_pat = rf"\b{n}(?:['’]s)?\b\]?\s*[:—-]?\s*[\"“]"
    return bool(re.search(quote_pat, scanned, re.IGNORECASE))


def _ref_contraction_placed(sentence, name):
    narr = ch._narration_only(sentence or "", False)[0]
    for m in re.finditer(rf"\b{re.escape(name)}['’]s\s+(?:{ch._CONTRACTION_NEAR_ALT})\s+(?:the|a|an|his|her|their|its|your)\s+(\w+)(?:\s+(\w+))?", narr, re.IGNORECASE):
        if not ({(m.group(1) or "").lower(), (m.group(2) or "").lower()} & set(ch._HOUSE_AREA_WORDS)):
            return True
    return False


def _ref_body_part_on_player(sentence, name):
    narr = ch._narration_only(sentence or "", False)[0]
    return bool(re.search(rf"\b{re.escape(name)}['’]s\s+(?:{ch._BODY_PARTS_ALT})\s+(?!{ch._NOT_A_VERB})[a-z]+(?:\s+[\w'’]+){{0,3}}?\s+(?:you|your)\b", narr, re.IGNORECASE))


def _ref_placed_in_scene(sentence, name):
    narr = re.sub(r'"[^"]*"|“[^”]*”', " ", sentence or "")
    return bool(re.search(rf"\b{re.escape(name)}\b,?\s+(?:{ch._PLACED_PREP_ALT})\s+(?:the|a|an|his|her|their|its)\s+\w+", narr, re.IGNORECASE))


PAIRS = [
    (ch._stages_in_scene, _ref_stages_in_scene),
    (ch._contraction_placed, _ref_contraction_placed),
    (ch._body_part_on_player, _ref_body_part_on_player),
    (ch._placed_in_scene, _ref_placed_in_scene),
]

SCENES = NARRATIONS + [
    "Bo leans on the counter. Bo's photo watches from the wall. Bo's shadow leans over you.",
    "Bo: \"I called this.\" Bo \"what is this?\" @[Bo] — \"fine.\"",
    "Bo's been leaning on the door; Bo's by the window; Bo's near the kitchen island; Bo's near the sofa.",
    "Bo's hand rests on your shoulder. Bo's eyes narrow at you. Bo's hand on your shoulder last week. Bo's eyes in the photo.",
    "Bo, on the bench. Bo by the crates. Bo isn't on the landing. \"Bo by the door,\" she said.",
    "Bo Kay's hand rests on your arm and Bo Kay stands up. O'Neil's face turns toward your seat; O'Neil nods.",
    "ALBA PERCHES. alba's HOH room stands open. Alba’s hands tremble over your cup.",
    "I heard Bo won the comp. A mention only.",
    "", "Bo", "A+B (C) nods; A+B (C): \"hi\"",
]
NAMES = ["Bo", "Bo Kay", "O'Neil", "Alba", "Alba Zeda", "A+B (C)", "D.J.", "Mary Ann", "Nope"] + ROSTER15


def test_sibling_patterns_same_decision_as_the_reference():
    for fn, ref in PAIRS:
        for t in SCENES:
            for n in NAMES:
                assert fn(t, n) == ref(t, n), (fn.__name__, t, n)


def test_sibling_patterns_compile_nothing_once_warm(monkeypatch):
    for fn, _ in PAIRS:
        for n in ROSTER15:
            for t in SCENES:
                fn(t, n)
    re.purge()
    for fn, _ in PAIRS:  # re-warm the static (name-free) patterns the purge also evicted; only name-built ones are under test
        fn(SCENES[0], "")
    calls = []
    import re._compiler as _rc
    real = _rc.compile
    monkeypatch.setattr(_rc, "compile", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    for fn, _ in PAIRS:
        before = len(calls)
        for n in ROSTER15:
            for t in SCENES:
                fn(t, n)
        assert len(calls) == before, f"{fn.__name__}: {len(calls) - before} compiles on a warm pass"
    # the name-sensitive staging path of the real chain: _name_staged_unique over the roster
    for n in ROSTER15:
        ch._name_staged_unique(SCENES[0], n, ch._first_name_counts(ROSTER15))
    assert len(calls) == 0


def test_sibling_caches_are_bounded():
    for f in (ch._inanimate_owned_pattern, ch._staging_verb_pattern, ch._staging_quote_pattern,
              ch._contraction_placed_pattern, ch._body_part_pattern, ch._placed_pattern):
        assert f.cache_info().maxsize is not None

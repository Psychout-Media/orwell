"""ORW-1779: the sighting check compiled ~900 regexes per turn on the event loop. It now finds names once per sentence with patterns compiled once per roster, deciding exactly as before.
Pure: no model. Roles only (synthetic tokens)."""
import importlib
import re

ch = importlib.import_module("routes.chat_helpers")


def _reference(narration, roster, allowed=()):
    """The pre-ORW-1779 implementation, copied verbatim."""
    if not narration or not roster:
        return []
    roster = [str(n) for n in roster if n]
    first_counts = ch._first_name_counts(roster)
    allowed_l = {str(a).lower() for a in allowed}

    def _forms(full: str) -> list:
        parts = full.split()
        return [full] + ([parts[0]] if len(parts) > 1 and first_counts.get(parts[0].lower(), 0) == 1 else [])

    text = re.sub(r"\(\([^)]*\)\)", " ", narration, flags=re.DOTALL)
    out: list = []
    for sentence in re.split(r"(?<=[.!?\n])", text):
        if not ch._room_keys(sentence):
            continue
        for seer in roster:
            if seer.lower() in allowed_l or any(f.lower() in allowed_l for f in _forms(seer)):
                continue
            for subject in roster:
                if subject == seer:
                    continue
                for a in _forms(seer):
                    for b in _forms(subject):
                        if re.search(rf"\b{re.escape(a)}\b[^.!?\n]{{0,25}}?\b{ch._SIGHTING_VERBS}\b[^.!?\n]{{0,25}}?\b{re.escape(b)}\b", sentence, re.IGNORECASE):
                            if (seer, subject) not in out:
                                out.append((seer, subject))
    return out


FIRSTS = ["Alba", "Brin", "Cade", "Dora", "Egan", "Fern", "Gale", "Hugo", "Iris", "Jude", "Kira", "Lars", "Mona", "Nils", "Opal"]
ROSTER15 = [f"{f} Zed{chr(97 + i)}" for i, f in enumerate(FIRSTS)]

NARRATION = (
    "The kitchen is warm and loud. Alba Zeda stirs a pot while Brin Zedb leans on the counter and laughs. "
    "\"Cade saw Dora in the bathroom earlier,\" Egan Zede says, dropping his voice. Fern Zedf rolls her eyes in the living room. "
    "Gale Zedg walks past the bedroom door and says nothing. Hugo Zedh spotted Iris Zedi near the pantry, or so Jude claims. "
    "Kira Zedk watches the backyard through the window. Lars Zedl and Mona Zedm argue quietly in the hallway about the veto. "
    "Nils Zedn noticed Opal Zedo by the pool and Opal waves back. Everyone drifts toward the kitchen again."
)


def test_fifteen_name_roster_compiles_nothing_once_warm(monkeypatch):
    """Structural, not wall-clock (ORW-1729): the old code asked re to compile ~900 patterns per call (past re's 512-entry cache);
    the new code compiles per name form once per roster, so a warm call asks re for nothing."""
    ch._unrecorded_sighting_claims(NARRATION, ROSTER15)  # warm the per-roster patterns
    calls = []
    import re._compiler as _rc  # only a cache MISS reaches the compiler
    real = _rc.compile
    monkeypatch.setattr(_rc, "compile", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    hits = ch._unrecorded_sighting_claims(NARRATION, ROSTER15)
    assert ("Cade Zedc", "Dora Zedd") in hits
    assert len(calls) == 0, f"{len(calls)} pattern compiles on a warm call"


FIXTURES = [
    ("Alba Zeda saw Brin Zedb in the kitchen.", ["Alba Zeda", "Brin Zedb", "Cade Zedc"], ()),
    ("Alba saw Brin in the kitchen.", ["Alba Zeda", "Brin Zedb"], ()),
    ("Alba's friend Brin saw Cade's bag in the kitchen.", ["Alba Zeda", "Brin Zedb", "Cade Zedc"], ()),
    ("Alba Zeda said she saw Alba Zedx in the kitchen.", ["Alba Zeda", "Alba Zedx"], ()),
    ("Mary Ann Lee saw Mary Ann in the bedroom.", ["Mary Ann Lee", "Mary Ann", "Bo Kay"], ()),
    ("Bo Kay saw Bo Kay in the bedroom, and Bo Kay saw Cy Dee in the bedroom.", ["Bo Kay", "Cy Dee"], ()),
    ("The kitchen was empty. Nobody was around at all.", ["Alba Zeda", "Brin Zedb"], ()),
    ("Alba Zeda and Brin Zedb sat in the kitchen.", ["Alba Zeda", "Brin Zedb"], ()),
    ("Alba Zeda caught   sight of Brin Zedb in the bathroom.", ["Alba Zeda", "Brin Zedb"], ()),
    ("Alba Zeda ran into Brin Zedb in the bathroom. Brin Zedb bumped into Alba Zeda in the kitchen.", ["Alba Zeda", "Brin Zedb"], ()),
    ("Alba Zeda saw Brin Zedb in the kitchen.", ["Alba Zeda", "Brin Zedb"], ("Alba Zeda",)),
    ("Alba Zeda saw Brin Zedb in the kitchen.", ["Alba Zeda", "Brin Zedb"], ("alba",)),
    ("((Alba Zeda saw Brin Zedb in the kitchen.)) Cade Zedc saw Brin Zedb in the bedroom.", ["Alba Zeda", "Brin Zedb", "Cade Zedc"], ()),
    ("Alba Zeda saw Brin Zedb in the kitchen and noticed Cade Zedc in the kitchen.", ["Alba Zeda", "Brin Zedb", "Cade Zedc"], ()),
    ("Alba Zeda noticed saw Brin Zedb in the kitchen, spotted Cade Zedc there.", ["Alba Zeda", "Brin Zedb", "Cade Zedc"], ()),
    ("Alba Zeda sawBrin Zedb in the kitchen; Brin Zedb saw Alba Zeda.", ["Alba Zeda", "Brin Zedb"], ()),
    ("Alba Zeda said hello. Then she saw Brin Zedb in the kitchen.", ["Alba Zeda", "Brin Zedb"], ()),
    ("Alba Zeda " + "x" * 30 + " saw Brin Zedb in the kitchen.", ["Alba Zeda", "Brin Zedb"], ()),
    ("Alba Zeda saw " + "x" * 30 + " Brin Zedb in the kitchen.", ["Alba Zeda", "Brin Zedb"], ()),
    ("Alba Zeda " + "x" * 24 + " saw " + "y" * 24 + " Brin Zedb in the kitchen.", ["Alba Zeda", "Brin Zedb"], ()),
    ("Alba Zeda saw Alba in the kitchen.\nBrin Zedb seen by Alba Zeda in the pool.", ["Alba Zeda", "Brin Zedb"], ()),
    ("ALBA ZEDA SAW brin in the KITCHEN.", ["Alba Zeda", "Brin Zedb"], ()),
    ("Al saw Alba in the kitchen. Alba Zeda saw Al in the kitchen.", ["Al", "Alba Zeda"], ()),
    ("O'Neil Roe saw D.J. Poe in the kitchen.", ["O'Neil Roe", "D.J. Poe"], ()),
    (NARRATION, ROSTER15, ()),
    (NARRATION, ROSTER15, ("Cade Zedc", "Nils Zedn")),
]


def test_same_pairs_as_the_reference_on_a_varied_fixture_set():
    for narration, roster, allowed in FIXTURES:
        assert ch._unrecorded_sighting_claims(narration, roster, allowed) == _reference(narration, roster, allowed), narration


def test_pattern_set_is_built_once_per_roster():
    ch._sighting_form_patterns.cache_clear()
    roster = ["Alba Zeda", "Brin Zedb", "Cade Zedc"]
    narr = "Alba Zeda saw Brin Zedb in the kitchen."
    first = ch._unrecorded_sighting_claims(narr, roster)
    misses = ch._sighting_form_patterns.cache_info().misses
    assert misses == 1
    assert ch._unrecorded_sighting_claims(narr, roster) == first
    ch._unrecorded_sighting_claims("Brin Zedb saw Cade Zedc in the bedroom.", roster)
    info = ch._sighting_form_patterns.cache_info()
    assert info.misses == misses and info.hits >= 2
    assert info.maxsize is not None

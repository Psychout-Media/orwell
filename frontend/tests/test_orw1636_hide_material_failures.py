"""ORW-1636: a cast photo that failed its check and is kept after its retry is hidden when the failure is MATERIAL (it contradicts the card), shown when it is only an artefact or cosmetic.
Read-side only: the roster ref and the photo route; the file and manifest stay (no regeneration, no spend). Roles only."""
import importlib

import pytest

portraits = importlib.import_module("src.orwell_portraits")

MATERIAL = ["wrong-age", "wrong-gender", "wrong-presentation", "missing-feature", "not-one-person"]
ARTEFACT = ["watermark", "text-or-logo", "frame-or-border", "bad-hands", "bad-held-object", "bad-proportions", "skin-patch"]
COSMETIC = ["messy-hair", "mouth-mid-word", "eyes-off", "not-a-real-photo", "fake-clothes", "wrong-clothes"]


@pytest.fixture
def tmp_portraits(tmp_path, monkeypatch):
    monkeypatch.setattr(portraits, "PORTRAITS_DIR", tmp_path / "portraits")
    portraits._JSON_CACHE.clear()
    yield
    portraits._JSON_CACHE.clear()


def _store(user, hid, **entry):
    d = portraits.user_portrait_dir(user)
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{hid}.png").write_bytes(b"x")
    man = portraits.load_manifest(user)
    man[hid] = {"file": f"{hid}.png", "name": "n", **entry}
    portraits._save_manifest(user, man)


def _failed(*codes, **extra):
    return {"check": {"ok": False, "problems": list(codes), "reshot": True}, **extra}


@pytest.mark.parametrize("code", MATERIAL)
def test_a_material_failure_after_the_retry_is_hidden_on_the_roster_and_the_photo_route(tmp_portraits, code):
    _store("u", "npc1", **_failed(code))
    assert portraits.portrait_ref("u", "npc1") is None
    assert portraits.portrait_shown_file("u", "npc1") is None
    assert portraits.portrait_file("u", "npc1") is not None   # still on disk: nothing regenerates or re-spends


@pytest.mark.parametrize("code", ARTEFACT + COSMETIC)
def test_artefact_and_cosmetic_failures_stay_shown(tmp_portraits, code):
    _store("u", "npc1", **_failed(code))
    assert portraits.portrait_ref("u", "npc1")
    assert portraits.portrait_shown_file("u", "npc1") is not None


def test_one_material_code_among_cosmetic_ones_hides(tmp_portraits):
    _store("u", "npc1", **_failed("messy-hair", "wrong-age"))
    assert portraits.portrait_ref("u", "npc1") is None


def test_a_passing_or_unchecked_or_unverified_photo_is_shown(tmp_portraits):
    _store("u", "a", check={"ok": True, "problems": []})
    _store("u", "b")                                                   # no check at all (check off, or an older photo)
    _store("u", "c", check={"ok": False, "problems": ["wrong-age"], "unverified": True})   # no verdict: not a failure
    for h in "abc":
        assert portraits.portrait_ref("u", f"{h}"), h


def test_a_player_uploaded_photo_is_never_hidden(tmp_portraits):
    _store("u", "npc1", source="upload", **_failed("wrong-age"))
    assert portraits.portrait_ref("u", "npc1")


def test_a_photo_the_upgrader_may_still_redo_is_shown_until_its_retries_are_spent(tmp_portraits, monkeypatch):
    monkeypatch.setattr(portraits, "check_reshoot_cap", lambda user=None: 3)   # a cap that allows upgrader passes (the default allows none)
    _store("u", "npc1", **_failed("wrong-gender"), checkRetries=0)
    assert portraits.portrait_ref("u", "npc1")                                  # a better shot is on its way: shown meanwhile
    _store("u", "npc1", **_failed("wrong-gender"), checkRetries=2)
    assert portraits.portrait_ref("u", "npc1") is None                          # retries spent, still wrong: hidden
    _store("u", "npc1", **_failed("wrong-gender"), checkRetries=2, checkRetryOwed=True)
    assert portraits.portrait_ref("u", "npc1")                                  # a retry still owed: shown


def test_a_later_passing_shot_shows_again(tmp_portraits):
    _store("u", "npc1", **_failed("not-one-person"))
    assert portraits.portrait_ref("u", "npc1") is None
    _store("u", "npc1", check={"ok": True, "problems": [], "reshot": True})
    assert portraits.portrait_ref("u", "npc1")


def test_the_reshoot_cap_and_the_retry_list_are_untouched(tmp_portraits):
    _store("u", "npc1", **_failed("wrong-age"))
    assert portraits.check_reshoot_cap("u") == portraits.PHOTO_CHECK_RESHOOT_CAP_DEFAULT
    assert portraits.check_retry_ids(portraits.load_manifest("u")) == []   # the hide neither adds nor removes a retry


def test_the_route_serves_the_shown_file_not_the_raw_one():
    import pathlib
    src = (pathlib.Path(__file__).resolve().parent.parent / "routes" / "orwell_routes.py").read_text()
    i = src.index('@router.get("/portrait/{houseguest_id}")')
    assert "portrait_shown_file" in src[i:i + 4500] and "orwell_portraits.portrait_file," not in src[i:i + 4500]

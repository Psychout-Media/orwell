import importlib

import pytest

P = importlib.import_module("src.orwell_prewarm")
USER = "orw1770-user"


@pytest.fixture
def cast(monkeypatch):
    """A finished, authored 3-houseguest warm with no face on disk (no warm task runs, no model is called)."""
    P._STATE.pop(P._key(USER), None)
    st = P._state(USER)
    st.author_started = True
    st.author_done.set()
    st.prompts = [{"houseguestId": f"hg{n}", "prompt": "p"} for n in range(3)]
    for e in st.prompts:
        st.npc_event(e["houseguestId"]).set()
    monkeypatch.setattr(P, "_warm_failed", lambda user, st: False)
    from src import orwell_portraits as portraits
    monkeypatch.setattr(portraits, "portrait_file", lambda user, hid: None)
    yield portraits
    P._STATE.pop(P._key(USER), None)


def test_photos_stage_is_skipped_when_images_are_off(cast, monkeypatch):
    monkeypatch.setattr(cast, "image_generation_switched_off", lambda user, **k: True)
    out = P.cast_progress(USER)
    assert out["faces"] == 0 and out["total"] == 3
    assert out["phase"] == "ready"
    assert "photos" not in out["readiness"]["pending"]
    from src import stage_events
    ev = stage_events.cast_stage(out)
    assert ev["state"] == "done" and "n" not in ev


def test_photos_stage_stays_owed_when_images_are_on(cast, monkeypatch):
    monkeypatch.setattr(cast, "image_generation_switched_off", lambda user, **k: False)
    out = P.cast_progress(USER)
    assert out["phase"] == "faces" and out["readiness"]["stage"] == "photos"


def test_switched_off_reads_the_setting_and_the_kill_switch(monkeypatch):
    from src import orwell_portraits as portraits
    monkeypatch.setattr(portraits, "image_gen_disabled", lambda: False)
    monkeypatch.setattr(portraits, "_image_settings", lambda user: (False, "", "medium"))
    assert portraits.image_generation_switched_off("u") is True
    monkeypatch.setattr(portraits, "_image_settings", lambda user: (True, "", "medium"))
    monkeypatch.setattr(portraits, "_no_image_endpoint", lambda user, fresh=False: False)
    assert portraits.image_generation_switched_off("u") is False
    monkeypatch.setattr(portraits, "image_gen_disabled", lambda: True)
    assert portraits.image_generation_switched_off("u") is True


def test_no_image_endpoint_counts_as_off_and_is_cached(monkeypatch):
    from src import orwell_portraits as portraits, ai_interaction
    monkeypatch.setattr(portraits, "image_gen_disabled", lambda: False)
    monkeypatch.setattr(portraits, "_image_settings", lambda user: (True, "", "medium"))
    portraits._NO_ENDPOINT_CACHE.clear()
    calls = []
    monkeypatch.setattr(ai_interaction, "image_capable_endpoint_state", lambda owner=None: calls.append(1) or False)
    assert portraits.image_generation_switched_off("u") is True
    assert portraits.image_generation_switched_off("u") is True
    assert len(calls) == 1  # the second poll rides the cache
    portraits._NO_ENDPOINT_CACHE.clear()
    monkeypatch.setattr(ai_interaction, "image_capable_endpoint_state", lambda owner=None: True)
    assert portraits.image_generation_switched_off("u") is False
    portraits._NO_ENDPOINT_CACHE.clear()


def test_a_chosen_image_model_with_no_endpoint_still_counts_as_off(monkeypatch):
    """ORW-1777: `image_model` always has a value (the shipped default when nothing was saved), and every image model, fal.ai included, needs an endpoint row.
    A model name alone used to keep photos owed, so a DeepSeek-only install waited on photos that cannot come."""
    from src import orwell_portraits as portraits
    monkeypatch.setattr(portraits, "image_gen_disabled", lambda: False)
    monkeypatch.setattr(portraits, "_image_settings", lambda user: (True, "some-image-model", "medium"))
    monkeypatch.setattr(portraits, "_no_image_endpoint", lambda user, fresh=False: True)
    assert portraits.image_generation_switched_off("u") is True
    monkeypatch.setattr(portraits, "_no_image_endpoint", lambda user, fresh=False: False)
    assert portraits.image_generation_switched_off("u") is False


def test_an_unreadable_endpoint_table_never_reads_as_photos_off(monkeypatch):
    """ORW-1777 self-review: a locked DB made has_image_capable_endpoint answer False, which the poll cache kept as "no endpoint": the cast would
    move in with no photos that could have been made. Unreadable is its own answer: photos stay owed and nothing is cached."""
    from src import orwell_portraits as portraits, ai_interaction
    monkeypatch.setattr(portraits, "image_gen_disabled", lambda: False)
    monkeypatch.setattr(portraits, "_image_settings", lambda user: (True, "", "medium"))
    portraits._NO_ENDPOINT_CACHE.clear()

    class _Locked:
        def query(self, *a, **k):
            raise RuntimeError("database is locked")

        def close(self):
            pass
    import src.database as dbm
    monkeypatch.setattr(dbm, "SessionLocal", lambda: _Locked())
    assert ai_interaction.image_capable_endpoint_state() is None and ai_interaction.has_image_capable_endpoint() is False
    assert portraits.image_generation_switched_off("u") is False
    assert "u" not in str(portraits._NO_ENDPOINT_CACHE)
    portraits._NO_ENDPOINT_CACHE.clear()

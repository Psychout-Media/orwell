"""ORW-1490 part 2: the card text of a dealt season is mended without removing anything already said. Roles only."""
import asyncio

import pytest

from src import orwell_card_repair as R


def _run(c):
    return asyncio.run(c)


def _guest(**over):
    card = {"id": "npc:1", "name": "Nominee Seat", "age": 31, "genderPresentation": "man",
            "biography": "Nominee coaches a youth team. He is a 45-year-old early riser.",
            "identityConcept": "A patient coach who listens first.",
            "physicalCharacteristics": {"heightBuild": "tall, wiry", "hair": "short brown hair", "style": "plain",
                                        "wardrobe": ["a grey hoodie", "dark jeans"], "onCamera": "Laughs in the kitchen.",
                                        "photoHair": "neat and short"}}
    card.update(over)
    return card


OTHER = {"id": "npc:2", "name": "Veto Winner", "age": 28, "genderPresentation": "woman",
         "biography": "Veto grew up by the sea. She sells houses.", "identityConcept": "A quick talker with a plan.",
         "physicalCharacteristics": {"heightBuild": "short", "hair": "black hair"}}


@pytest.fixture
def world(tmp_path, monkeypatch):
    from src import orwell_cast_authoring as A
    from src import orwell_engine, orwell_portraits
    w = {"cast": [_guest(), dict(OTHER)], "chat": [], "calls": [], "reshoots": [], "busy": False, "answer": None}
    monkeypatch.setattr(R, "REPORT_DIR", tmp_path)
    monkeypatch.setattr(R, "_transcript", lambda user: list(w["chat"]))
    monkeypatch.setattr(R, "_busy", lambda user: w["busy"])

    async def cast(user):
        return {"started": True, "house": w["cast"]}

    async def empty(user=None):
        return {}

    async def write(hid, repairs, user=None):
        w["calls"].append((hid, repairs))
        return w["answer"] or {"accepted": True, "fields": [r["field"] for r in repairs], "refused": [], "traitCodes": []}
    monkeypatch.setattr(A, "full_cast_for", cast)

    async def no_model(user=None):
        return None  # no authoring model: the fit audit looks again on a later tick. Pinned here so a model left configured by an earlier test on the same worker cannot change what a tick does.
    monkeypatch.setattr(A, "resolve_authoring_llm_fn", no_model)
    for name in ("day_ledger", "season_recap", "get_visible_state"):
        monkeypatch.setattr(orwell_engine, name, empty)
    monkeypatch.setattr(orwell_engine, "record_card_repair", write)
    monkeypatch.setattr(orwell_portraits, "kickoff_authored_reshoot", lambda hid, user: w["reshoots"].append(hid))
    return w


def _outcomes():
    return {(e["id"], e["field"], e["rule"]): e["outcome"] for e in R.load_report("u")["entries"]}


def test_neither_side_said_is_repaired_as_a_new_cast_would(world):
    assert _run(R.repair_tick("u")) == "checked"
    hid, repairs = world["calls"][0]
    assert hid == "npc:1"
    assert repairs == [{"field": "biography", "rule": "story-age",
                        "value": "Nominee coaches a youth team. He is a 31-year-old early riser."}]
    assert _outcomes()[("npc:1", "biography", "story-age")] == "repaired"


@pytest.mark.parametrize("line", ["Nominee shrugs. \"I'm 45, I've seen worse.\"", "Nominee, forty-five and unbothered, sits down."])
def test_a_said_value_is_never_removed(world, line):
    world["chat"] = [line]
    _run(R.repair_tick("u"))
    assert world["calls"][0][1] == []
    assert _outcomes()[("npc:1", "biography", "story-age")] == "left"


def test_the_same_number_said_about_someone_else_does_not_block(world):
    world["chat"] = ["Veto Winner counts 45 steps to the yard."]
    _run(R.repair_tick("u"))
    assert [r["field"] for r in world["calls"][0][1]] == ["biography"]


@pytest.mark.parametrize("chat,kept", [([], "tall"), (["Nominee is short next to the door."], "short"),
                                       (["Nominee is tall enough to reach it."], "tall")])
def test_a_two_sided_fault_keeps_the_side_that_was_said(world, chat, kept):
    pc = {**_guest()["physicalCharacteristics"], "heightBuild": "tall, short, wiry"}
    world["cast"][0] = _guest(biography="Nominee coaches a youth team.", physicalCharacteristics=pc)
    world["chat"] = chat
    _run(R.repair_tick("u"))
    assert world["calls"][0][1] == [{"field": "heightBuild", "rule": "build-contradiction", "value": f"{kept}, wiry"}]
    assert world["reshoots"] == ["npc:1"]


def test_both_sides_said_changes_nothing_and_records_it(world):
    pc = {**_guest()["physicalCharacteristics"], "heightBuild": "tall, short, wiry"}
    world["cast"][0] = _guest(biography="Nominee coaches a youth team.", physicalCharacteristics=pc)
    world["chat"] = ["Nominee is tall.", "Nominee is short."]
    _run(R.repair_tick("u"))
    assert world["calls"][0][1] == [] and world["reshoots"] == []
    assert _outcomes()[("npc:1", "heightBuild", "build-contradiction")] == "left"


def test_an_unworn_signature_is_cleared_unless_it_was_said(world):
    pc = {**_guest()["physicalCharacteristics"], "lookSignature": "a plain black beanie"}
    world["cast"][0] = _guest(biography="Nominee coaches a youth team.", physicalCharacteristics=pc)
    _run(R.repair_tick("u"))
    assert world["calls"][0][1] == [{"field": "lookSignature", "rule": "signature-not-worn", "clear": True}]
    world["cast"][0] = _guest(name="Nominee Again", biography="Nominee coaches a youth team.", physicalCharacteristics=pc)
    world["chat"] = ["Nominee tugs the beanie down."]
    _run(R.repair_tick("u"))
    assert world["calls"][-1][1] == []


def test_one_houseguest_a_tick_then_done_and_a_clean_card_writes_nothing(world):
    assert [_run(R.repair_tick("u")) for _ in range(3)] == ["checked", "checked", "done"]
    assert world["calls"][1] == ("npc:2", [])
    assert not [e for e in R.load_report("u")["entries"] if e["id"] == "npc:2"]


def test_nothing_runs_during_a_turn(world):
    world["busy"] = True
    assert _run(R.repair_tick("u")) == "waiting"
    assert world["calls"] == []


def test_a_failure_is_recorded_and_retried_with_a_growing_wait(world):
    world["answer"] = {"accepted": False, "reason": "no-game"}
    assert _run(R.repair_tick("u", now=1000.0)) == "failed"
    assert R.load_report("u")["guests"]["npc:1"]["nextAt"] == 1300.0
    world["answer"] = None
    _run(R.repair_tick("u", now=1001.0))          # the other houseguest goes while this one waits
    assert _run(R.repair_tick("u", now=1002.0)) == "waiting"
    assert _run(R.repair_tick("u", now=1300.0)) == "checked"


def test_an_unreadable_record_repairs_nothing(world, monkeypatch):
    def boom(user):
        raise OSError("no database")
    monkeypatch.setattr(R, "_transcript", boom)
    assert _run(R.repair_tick("u")) == "failed"
    assert world["calls"] == []


def test_the_report_holds_codes_never_card_text(world):
    _run(R.repair_tick("u"))
    assert "coaches" not in R.report_path("u").read_text("utf-8")


def test_a_version_bump_checks_a_dealt_season_again(world, monkeypatch):
    _run(R.repair_tick("u"))
    _run(R.repair_tick("u"))
    monkeypatch.setattr(R, "CHECK_VERSION", R.CHECK_VERSION + 1)
    assert _run(R.repair_tick("u")) == "checked"


def test_the_transcript_read_is_the_players_own_chat():
    import uuid

    from core.database import ChatMessage, Session, SessionLocal, init_db
    init_db()
    mine, theirs = f"u-{uuid.uuid4().hex}", f"u-{uuid.uuid4().hex}"
    db = SessionLocal()
    sids = []
    try:
        for owner, line in ((mine, "mine to read"), (theirs, "not mine")):
            sid = uuid.uuid4().hex
            sids.append(sid)
            db.add(Session(id=sid, name="game", endpoint_url="x", model="x", owner=owner))
            db.add(ChatMessage(id=uuid.uuid4().hex, session_id=sid, role="assistant", content=line))
        db.commit()
        got = R._transcript(mine)
        assert "mine to read" in got and "not mine" not in got
    finally:
        db.query(ChatMessage).filter(ChatMessage.session_id.in_(sids)).delete(synchronize_session=False)
        db.query(Session).filter(Session.id.in_(sids)).delete(synchronize_session=False)
        db.commit()
        db.close()


def test_the_background_upgrader_runs_the_card_pass_even_with_images_off(monkeypatch):
    from src import orwell_portrait_upgrade as U
    from src import orwell_portraits as P
    seen = []

    async def tick(user, now=None):
        seen.append(user)
        return "idle"
    monkeypatch.setattr(R, "repair_tick", tick)
    monkeypatch.setattr(P, "image_gen_disabled", lambda: True)
    _run(U.upgrade_tick("u"))
    assert seen == ["u"]


def test_lines_the_engine_deals_itself_are_not_faults():
    pc = {**_guest()["physicalCharacteristics"], "style": "a polo, a visor, a loop of keys on a lanyard"}
    card = _guest(vocation="tattoo artist", physicalCharacteristics=pc,
                  biography="Outside the house, they are a tattoo artist who sets a goal for every day.")
    assert R.findings(card, [card]) == []


def test_a_nameless_line_counts_only_when_it_speaks_of_someone_like_them():
    card = _guest()
    assert R.was_said(["He tugs the beanie down."], card, [card, OTHER], {"beanie"})
    assert not R.was_said(["I take a short walk."], card, [card, OTHER], {"short"})


@pytest.mark.parametrize("refused", [False, True])
def test_a_shown_face_is_never_deleted_before_the_new_one_exists(monkeypatch, tmp_path, refused):
    from src import orwell_engine, orwell_portrait_upgrade as U, orwell_portraits as P
    seen = []
    monkeypatch.setattr(P, "load_manifest", lambda user: {P._safe_id("npc:1"): {"file": "a.png", "fingerprint": "old"}})
    monkeypatch.setattr(P, "portrait_file", lambda user, hid: tmp_path / "a.png")
    monkeypatch.setattr(P, "image_gen_disabled", lambda: False)
    monkeypatch.setattr(P, "_look_fingerprint", lambda p: "new")
    monkeypatch.setattr(P, "_rebaseline_fingerprint", lambda user, hid, fp: seen.append(("baseline", fp)))
    monkeypatch.setattr(P, "discard_portraits", lambda *a: pytest.fail("deleted the shown face"))
    monkeypatch.setattr(P, "kickoff_authored_reshoot", lambda *a: pytest.fail("took the delete-first path"))

    async def prompt(hid, user=None):
        return {"prompt": "p"}

    async def shoot(user, sid, card):
        seen.append(("shoot", sid))
        if refused:
            raise RuntimeError("HTTP 402")
        return True
    monkeypatch.setattr(orwell_engine, "get_portrait_prompt", prompt)
    monkeypatch.setattr(U, "shoot_one", shoot)
    if refused:
        with pytest.raises(RuntimeError):
            _run(R._reshoot("npc:1", {}, "u"))
    else:
        _run(R._reshoot("npc:1", {}, "u"))
    assert seen == [("baseline", "new"), ("shoot", "npc:1")]  # the baseline first, so no later sweep deletes it


def _fit_model(world, monkeypatch, piece="a grey hoodie"):
    from src import orwell_cast_authoring as A
    world["asked"] = []

    async def fake_pass(cards, llm_fn, write, *, owner=None, defer=True, report=None, **kw):
        world["asked"].append(len(cards))
        res = await write("npc:1", {"wardrobe": ["a linen shirt", "dark jeans"]})
        report.update(audit_ok=True, owed=[] if res.get("accepted") else ["npc:1"])
        return 1

    async def resolve(owner):
        return object()
    monkeypatch.setattr(A, "fit_audit_pass", fake_pass)
    monkeypatch.setattr(A, "resolve_authoring_llm_fn", resolve)


def _until_done(limit=8):
    out = []
    for _ in range(limit):
        out.append(_run(R.repair_tick("u")))
        if out[-1] == "done":
            break
    return out


def test_a_dealt_season_gets_the_outfit_audit_once(world, monkeypatch):
    _fit_model(world, monkeypatch)
    _until_done()
    assert world["asked"] == [2]
    assert any(r["rule"] == "fit-audit" and r["field"] == "wardrobe" for _, rs in world["calls"] for r in rs)
    _run(R.repair_tick("u"))
    assert world["asked"] == [2]


def test_the_outfit_audit_never_takes_off_a_piece_already_said(world, monkeypatch):
    world["chat"] = ["Nominee pulls the grey hoodie tight and sits down."]
    _fit_model(world, monkeypatch)
    _until_done()
    assert not any(r["rule"] == "fit-audit" for _, rs in world["calls"] for r in rs)
    assert any(e["rule"] == "fit-audit" and e["why"] == "already-said" for e in R.load_report("u")["entries"])
    assert world["asked"] == [2], "a refusal for something said is final, not retried"


def test_a_season_casting_just_audited_is_not_asked_again(world, monkeypatch):
    _fit_model(world, monkeypatch)
    _run(R.note_fit_audited("u"))
    _until_done()
    assert world["asked"] == []

"""ORW-1382: the scene breaker's predicate rebuilt on the engine's roster + a closed set of claim forms (`src/scene_claims.py`). Precision and recall are MEASURED on the labelled set
(`support_orw1382_labels.py`: invented sentences; the reviews' own AB/AC labels are added there when they arrive). Pure: no model, no engine."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from src import scene_claims as sc
from support_orw1382_labels import KEEP, LIVE, MUST_CATCH


@pytest.mark.parametrize("text,kind", MUST_CATCH)
def test_every_must_catch_contradiction_is_caught(text, kind):
    got = sc.contradictions(text, LIVE)
    assert [c.kind for c in got] == [kind], text


@pytest.mark.parametrize("text", KEEP)
def test_no_honest_sentence_is_a_finding(text):
    assert sc.contradictions(text, LIVE) == [], text


def test_precision_and_recall_on_the_labelled_set_are_reported_and_perfect():
    tp = sum(1 for t, _ in MUST_CATCH if sc.contradictions(t, LIVE))
    fp = sum(1 for t in KEEP if sc.contradictions(t, LIVE))
    fn = len(MUST_CATCH) - tp
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    print(f"ORW-1382 labelled set: must-catch={len(MUST_CATCH)} keep={len(KEEP)} tp={tp} fp={fp} fn={fn} precision={precision:.3f} recall={recall:.3f}")
    assert precision >= 0.90 and recall >= 0.90  # the card's bar (>= 90% labelled precision); the set has no false positive today
    assert fp == 0 and fn == 0


def test_a_claim_the_board_holds_is_not_a_finding():
    live = dict(LIVE, evictedNames=["Ana Reed"], evicted=1, vetoHolderName="Cy Moss")
    for t in ("Ana Reed was voted out.", "The house voted Ana Reed out.", "Cy Moss won the veto.", "Bo Lane won HOH.", "Cy Moss was nominated."):
        assert sc.contradictions(t, live) == [], t


def test_an_unreadable_board_judges_nothing():
    assert sc.contradictions("Ana Reed was voted out.", {}) == []
    assert sc.contradictions("Ana Reed was voted out.", None) == []  # type: ignore[arg-type]


def test_a_true_negation_is_never_a_finding_in_any_phase():
    for phase in ("premiere", "nominations", "veto", "eviction", "finale"):
        live = dict(LIVE, phase=phase)
        for t in ("Nobody has been voted out yet.", "No one has been evicted.", "Ana Reed has not been voted out.", "Not a single houseguest has been voted out."):
            assert sc.contradictions(t, live) == [], (phase, t)


def test_only_the_narrators_voice_counts():
    assert sc.contradictions('"Ana Reed was voted out," Eli Stone says.', LIVE) == []
    assert [c.kind for c in sc.contradictions('Eli Stone nods. "Fine." Ana Reed was voted out.', LIVE)] == ["evicted"]


def test_the_breaker_reports_roster_claims_only_with_the_setting_on_and_counts_them(monkeypatch):
    from routes import chat_helpers as ch
    from src import guard_cuts
    live = {"week": 3, "phase": "nominations", "hohName": "Bo Lane", "nomNames": [], "vetoHolderName": None, "evictedNames": [], "activeNames": ["Ana Reed", "Bo Lane"], "playerName": "Wren Alder"}
    monkeypatch.setenv("ORWELL_SCENE_ROSTER_CLAIMS", "0")
    assert ch.scene_break_verdict("The house voted Ana Reed out.", None, live) == []
    monkeypatch.delenv("ORWELL_SCENE_ROSTER_CLAIMS", raising=False)  # the shipped default is on
    v = ch.scene_break_verdict("The house voted Ana Reed out.", None, live)
    assert [(c.kind, c.fact_key, c.answered) for c in v] == [("roster", "evicted", True)]
    monkeypatch.setenv("ORWELL_FLAGS_OFF", "1")
    assert ch.scene_break_verdict("The house voted Ana Reed out.", None, live) == []


def test_precision_and_recall_on_the_review_labelled_sentences():
    """Kevin's side's REVIEW-AB / REVIEW-AC sentences (auto-extracted, NOT hand-checked, invented): the roster-form items (a rostered name plus an evict / nominate / HOH / veto word). The count-form items (kitchen is empty,
    N of you are left, the vote is seven to three) are ORW-1377's predicate, not this one, and are left out. Kevin's side's ruling (ORW-1382, 12-04): "Ana Reed was evicted last night." is relabelled must-catch (the extraction's mistake), and "Cy Moss wins HOH! he jokes, mimicking the host." stays keep (the attribution clause is in the same sentence)."""
    import json
    import re
    rows = json.load(open(os.path.join(os.path.dirname(__file__), "support_orw1382_review_labels.json"), encoding="utf-8"))
    names = ["Ana Reed", "Bo Lane", "Cy Moss", "Dana Fox", "Kai Ford"]
    live = dict(LIVE, hohName=None, nomNames=[], vetoHolderName=None, evictedNames=[], activeNames=names)
    rel = re.compile(r"evict|voted|nominat|HOH|Head of Household|veto|block", re.I)
    use = [r for r in rows if rel.search(r["text"]) and any(n in r["text"] for n in names)]
    tp = sum(1 for r in use if r["label"] == "must_catch" and sc.contradictions(r["text"], live))
    fn = sum(1 for r in use if r["label"] == "must_catch" and not sc.contradictions(r["text"], live))
    fp = sum(1 for r in use if r["label"] != "must_catch" and sc.contradictions(r["text"], live))
    precision, recall = tp / (tp + fp), tp / (tp + fn)
    print(f"ORW-1382 review set: used={len(use)} of {len(rows)} tp={tp} fp={fp} fn={fn} precision={precision:.3f} recall={recall:.3f}")
    assert len(use) >= 55
    assert precision >= 0.90 and recall >= 0.90
    assert fp == 0 and fn == 0


def test_the_held_out_set_after_the_forms_were_widened():
    """Kevin's side's held-out set (36 sentences, 3 boards). It was run BLIND first (precision 1.000, recall 0.167: the forms were too narrow); the forms were then widened from the CAUSE list (active voice,
    holds / took off / replaced, trailing phrases, unique first or last names, a role without a name, several claims per sentence), so this set is now TUNED too: a fresh set must confirm it before promotion."""
    import json
    d = json.load(open(os.path.join(os.path.dirname(__file__), "support_orw1382_held_out.json"), encoding="utf-8"))
    boards = {b["id"]: b for b in d["boards"]}
    tp = fp = fn = 0
    for x in d["sentences"]:
        b = boards[x["board"]]
        live = {"hohName": b["hoh"], "nomNames": b["nominees"], "vetoHolderName": b["veto_holder"], "evictedNames": b["evicted"], "activeNames": b["houseguests"], "playerName": "Wren Alder", "phase": b["phase"]}
        hit = bool(sc.contradictions(x["text"], live))
        must = x["label"] == "must_catch"
        tp += must and hit
        fn += must and not hit
        fp += (not must) and hit
    print(f"ORW-1382 held-out (tuned): tp={tp} fn={fn} fp={fp}")
    assert fp == 0 and (fp, fn) == (0, 0), (fp, fn)


def _measure(fixture):
    import json
    d = json.load(open(os.path.join(os.path.dirname(__file__), fixture), encoding="utf-8"))
    boards = {b["id"]: b for b in d["boards"]}
    tp = fp = fn = 0
    for x in d["sentences"]:
        b = boards[x["board"]]
        live = {"hohName": b["hoh"], "nomNames": b["nominees"], "vetoHolderName": b["veto_holder"], "evictedNames": b["evicted"], "activeNames": b["houseguests"], "playerName": "Wren Alder", "phase": b["phase"]}
        hit = bool(sc.contradictions(x["text"], live))
        must = x["label"] == "must_catch"
        tp += must and hit
        fn += must and not hit
        fp += (not must) and hit
    return tp, fp, fn


def test_the_sealed_held_out_set_2_is_a_safe_net_not_a_recall_gate():
    """Coordinator ruling 2026-12-04: the closed forms are a NARROW SAFETY NET (precision 1.000, dark, raising questions only). Run once on the frozen rule, set 2 gave recall 3/18; the
    'every must-catch caught' criterion moved to ORW-1249's acceptance, measured on the one check. This test pins only what the net promises: it never reports a true claim."""
    tp, fp, fn = _measure("support_orw1382_held_out_2.json")
    print(f"ORW-1382 sealed set 2: tp={tp} fp={fp} fn={fn}")
    assert fp == 0


def _live_run_dev():
    import json
    return json.load(open(os.path.join(os.path.dirname(__file__), "support_orw1382_live_run_dev.json"), encoding="utf-8"))


def _score_live_run(half):
    d = _live_run_dev()
    tp = fp = fn = 0
    for it in d["items"]:
        if it["half"] != half or it["claims"] == "ambiguous":
            continue
        got = {(c.kind, c.name) for c in sc.roster_claims(it["text"], d["roster"]) if c.kind != "removed"}
        want = {tuple(c) for c in it["claims"]}
        tp, fp, fn = tp + len(got & want), fp + len(got - want), fn + len(want - got)
    return tp, fp, fn


@pytest.mark.parametrize("half", ["tune", "check"])
def test_the_frames_catch_the_live_narrators_own_claims(half):
    """ORW-1382 frames: on 68 sentences of REAL narration the closed forms alone caught 2 of 54 claims (the narrator writes "sits in the HOH chair", "the golden veto medallion around her neck",
    "still on the block", not "X won HOH"). The frames were shaped on the 'tune' half only; the 'check' half is measured, never tuned on. Zero false claims on both halves.
    A cue must be tied to the name (an adoption review found ordinary sentences such as "Ana corners the HOH" reported), which cost recall on 'check' (24 to 19 of 26): its floor is lower."""
    tp, fp, fn = _score_live_run(half)
    print(f"ORW-1382 live-run dev ({half}): claims={tp + fn} caught={tp} recall={tp / (tp + fn):.3f} false-claims={fp}")
    assert fp == 0
    assert tp / (tp + fn) >= (0.90 if half == "tune" else 0.70)


@pytest.mark.parametrize("text", [
    "Bo Lane does his best host voice, and the room cracks up: Ana Reed has been evicted.",
    "Kai Ford plays host for the camera: Ana Reed is the new Head of Household.",
    "The nurse, fresh off a 5-4 vote against Ana Reed, is right back on the block.",
    "Ana Reed, the former HOH, sits on the couch.",
    "Ana Reed nearly won HOH last week and sits in the kitchen.",
    "Ana Reed was in the HOH room last week, laughing.",
    "Ana Reed is not sitting in the HOH chair.",
    "If Ana Reed sits in the HOH chair, the house will riot.",
    "Is Ana Reed still on the block?",
    "Ana Reed stands by the veto comp table, waiting.",
])
def test_a_frame_needs_the_narrators_present_statement(text):
    live = dict(LIVE, hohName="Bo Lane", nomNames=["Cy Moss", "Dee Park"], vetoHolderName="Eli Stone")
    assert sc.contradictions(text, live) == []


@pytest.mark.parametrize("text,kind", [
    ("Ana Reed sits in the HOH chair, smiling.", "hoh"),
    ("Ana Reed stands before the nomination wheel.", "hoh"),
    ("The new HOH, Ana Reed, waves.", "hoh"),
    ("Ana Reed walks in, the golden veto medallion around her neck.", "veto"),
    ("Ana Reed and Eli Stone are still on the block.", "nominated"),
    ("She put Ana Reed and Cy Moss on the block.", "nominated"),
])
def test_a_frame_the_board_denies_is_a_finding(text, kind):
    live = dict(LIVE, hohName="Bo Lane", nomNames=["Cy Moss", "Dee Park"], vetoHolderName="Eli Stone")
    assert any(c.kind == kind and c.name == "Ana Reed" for c in sc.contradictions(text, live))


@pytest.mark.parametrize("text", [
    "Ana Reed is in the HOH room, chatting about snacks.",
    "Ana Reed sits on the floor in the HOH room.",
    "Ana Reed helps Bo Lane decorate his HOH room.",
    "Ana Reed congratulates the HOH with a stiff hug.",
    "Ana Reed corners the new HOH by the fridge.",
    "Ana Reed campaigns as the HOH listens.",
    "Ana Reed treats Kai Ford as HOH material.",
    "Ana Reed is HOH-obsessed.",
    "Ana Reed asks about her HOH week plans.",
    "Ana Reed knows her HOH win would change everything.",
    "Ana Reed glances at the two houseguests on the block.",
    "Ana Reed feels for everyone on the block.",
    "Ana Reed promises to keep Bo Lane company while he is on the block.",
    "Next to Ana Reed on the couch, Cy Moss is still on the block.",
    "Ana Reed's ally has been evicted.",
    "Ana Reed eyes the golden veto medallion on the table.",
    "Ana Reed laughs with the golden medallion Eli Stone won.",
    "Ana Reed knows who has been evicted before: nobody.",
])
def test_a_cue_near_a_name_is_not_a_claim_about_that_name(text):
    live = dict(LIVE, hohName="Bo Lane", nomNames=["Cy Moss", "Dee Park"], vetoHolderName="Eli Stone")
    assert sc.contradictions(text, live) == []


_HOH_RUNNING = {"week": 3, "phase": "hoh", "hohName": None, "nomNames": [], "vetoHolderName": None, "evictedNames": ["Cy Moss"], "activeNames": ["Ana Reed", "Bo Lane", "Eli Stone"], "playerName": "Wren Alder"}


@pytest.mark.parametrize("text", [
    "\"Bo Lane is winning this,\" Eli Stone guesses.", "Eli Stone hopes Bo Lane wins HOH.", "I think Bo Lane wins HOH.", "Maybe Bo Lane wins HOH, Eli Stone thinks.",  # a guess or a hope
    "Has Bo Lane won HOH?", "Is Bo Lane the new Head of Household?", "Who wins HOH, Bo Lane or Ana Reed?",  # a question
    "Bo Lane won HOH last week.", "Bo Lane was HOH last week.", "Back in week one, Ana Reed sat on the block and survived.", "Two weeks ago Ana Reed won the veto.", "Bo Lane, the outgoing HOH, cannot play.",  # looking back
])
def test_a_guess_a_question_or_a_look_back_during_a_running_competition_is_left_alone(text):
    from routes import chat_helpers as ch
    assert ch.scene_break_verdict(text, None, dict(_HOH_RUNNING)) == []


def test_the_narrator_naming_a_winner_early_is_still_a_finding():
    from routes import chat_helpers as ch
    for text in ("Bo Lane wins HOH!", "Bo Lane is the new Head of Household."):
        assert ch.scene_break_verdict(text, None, dict(_HOH_RUNNING)), text

"""ORW-1300: one ops trigger runs the labelled corpus and the 140 paraphrases inside the app (stubbed model here; no real calls)."""
import asyncio
import collections
import json

from src import reading_corpus_run as rcr


def test_the_paraphrase_set_is_ten_wordings_of_fourteen_intents():
    rows = rcr.paraphrase_rows()
    assert sorted(collections.Counter(r["intent"] for r in rows).values()) == [10] * 14
    assert len({r["text"] for r in rows}) == 140
    assert all(r["acts"][0]["kind"] for r in rows)


def test_one_trigger_gives_both_answers_with_no_message_text(tmp_path, monkeypatch):
    seen = []

    async def fake_run(limit=0, *, call=None, rows=None, model_override=None, confirm=False, baseline=False, social=False, stay=False, about=False, source=False, promise=False, statement=False, meeting=False):
        seen.append(None if rows is None else len(rows))
        assert model_override is None and confirm is False and baseline is False  # an empty trigger file changes nothing
        return {"n": len(rows or [])}

    monkeypatch.setattr(rcr, "run", fake_run)
    assert asyncio.run(rcr.serve_paraphrase_flag(str(tmp_path))) is False  # no flag, no calls
    assert seen == []
    (tmp_path / rcr.PARAPHRASE_FLAG).write_text("")
    assert asyncio.run(rcr.serve_paraphrase_flag(str(tmp_path))) is True
    assert seen == [None, 140, 36, 20, 20, 33, 35, 52, 40, 30]  # the ORW-1300 meeting-call rows last; the labelled corpus, the paraphrases, the ORW-1541 social rows, the ORW-1603 stay-plea rows, the ORW-1604 private-about rows, the ORW-1678 source rows, the ORW-899 promise rows, the ORW-781 statement rows
    assert not (tmp_path / rcr.PARAPHRASE_FLAG).exists()  # one request, one run
    out = json.loads((tmp_path / rcr.PARAPHRASE_RESULT).read_text())
    assert set(out) >= {"pass", "corpus", "paraphrases", "social", "finishedAt"} and out["pass"] is False


def test_the_per_intent_view_counts_outcomes_never_text():
    rows = rcr.paraphrase_rows()[:3]
    corpus = rcr._corpus()
    results = [({"proposals": [{"kind": "move", "targets": {"room": "kitchen"}, "words": "secret words"}]}, 1.0)] * 2 + [({"proposals": []}, 1.0)]
    view = rcr._by_intent(rows, results, corpus)
    assert view["move"]["n"] == 3 and view["move"]["correct"] == 2
    assert view["move"]["outcomes"] == {"move|kitchen": 2, "none": 1}
    assert "secret words" not in json.dumps(view)


def test_the_pass_flag_is_the_owners_bar():
    assert rcr.gate_pass([95, 100], 2, 2000, 100) is True  # exactly the owner's line: 95 percent recall, 2 percent wrong
    assert rcr.gate_pass([94, 100], 0, 10, 100) is False  # recall below 95
    assert rcr.gate_pass([100, 100], 3, 10, 100) is False  # wrong commits above 2 percent
    assert rcr.gate_pass([100, 100], 0, 2001, 100) is False
    assert rcr.gate_pass([0, 0], 0, 10, 100) is False  # nothing measured is not a pass


def test_promises_and_pitches_are_gated_as_game_changing():
    assert {"promise", "pitch"} <= rcr.DISPOSED_SOCIAL | rcr._corpus().COMMITTING

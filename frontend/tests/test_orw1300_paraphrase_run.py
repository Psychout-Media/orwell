"""ORW-1300: one ops trigger runs the labelled corpus and the 80 paraphrases inside the app (stubbed model here; no real calls)."""
import asyncio
import collections
import json

from src import reading_corpus_run as rcr


def test_the_paraphrase_set_is_ten_wordings_of_eight_intents():
    rows = rcr.paraphrase_rows()
    assert sorted(collections.Counter(r["intent"] for r in rows).values()) == [10] * 8
    assert len({r["text"] for r in rows}) == 80
    assert all(r["acts"][0]["kind"] for r in rows)


def test_one_trigger_gives_both_answers_with_no_message_text(tmp_path, monkeypatch):
    seen = []

    async def fake_run(limit=0, *, call=None, rows=None):
        seen.append(None if rows is None else len(rows))
        return {"n": len(rows or [])}

    monkeypatch.setattr(rcr, "run", fake_run)
    assert asyncio.run(rcr.serve_paraphrase_flag(str(tmp_path))) is False  # no flag, no calls
    assert seen == []
    (tmp_path / rcr.PARAPHRASE_FLAG).write_text("")
    assert asyncio.run(rcr.serve_paraphrase_flag(str(tmp_path))) is True
    assert seen == [None, 80]
    assert not (tmp_path / rcr.PARAPHRASE_FLAG).exists()  # one request, one run
    out = json.loads((tmp_path / rcr.PARAPHRASE_RESULT).read_text())
    assert set(out) >= {"corpus", "paraphrases", "finishedAt"}


def test_the_per_intent_view_counts_outcomes_never_text():
    rows = rcr.paraphrase_rows()[:3]
    corpus = rcr._corpus()
    results = [({"proposals": [{"kind": "move", "targets": {"room": "kitchen"}, "words": "secret words"}]}, 1.0)] * 2 + [({"proposals": []}, 1.0)]
    view = rcr._by_intent(rows, results, corpus)
    assert view["move"]["n"] == 3 and view["move"]["correct"] == 2
    assert view["move"]["outcomes"] == {"move|kitchen": 2, "none": 1}
    assert "secret words" not in json.dumps(view)

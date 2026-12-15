"""ORW-1300: the corpus rows the 12-11 dev batch got wrong are pinned to what they should read as, so a tuning pass cannot quietly move the target.

  corpus #66  a search read as a pitch (both runs)      corpus #131  a toast in the player's own words read as an advance (both runs)
  corpus #178 a wait invented for a plain intent        corpus #145  a move read as a call-over
  paraphrase #7 a move read as a call-over
  corpus #118 a remark about sleep already had read as a bed (the one wrong commit of the 12-14 dev run)
  corpus #128 a plain question, relabelled ask (Auditor ruling 2026-12-15)  corpus #150 an answered question inside talk, stays talk
The real reading is a model call (the corpus run, `POST /api/orwell/admin/reading-corpus`); this pins only the labels the run scores against. Roles only."""
import importlib.util
import os

import pytest

from src import reading_corpus_run as rcr

HERE = os.path.dirname(os.path.abspath(__file__))


def _corpus_rows():
    spec = importlib.util.spec_from_file_location("_c", os.path.join(HERE, "_reading_corpus.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.rows()


@pytest.mark.parametrize("index,kind", [(66, "search"), (131, "talk"), (178, "other"), (145, "move"), (118, "talk"), (128, "ask"), (150, "talk")])
def test_each_named_corpus_miss_keeps_its_label(index, kind):
    rows = _corpus_rows()
    assert len(rows) >= 200
    assert rows[index]["acts"][0]["kind"] == kind


def test_the_named_paraphrase_miss_keeps_its_label():
    row = rcr.paraphrase_rows()[7]
    assert row["acts"][0]["kind"] == "move"


def test_a_search_is_not_a_pitch_and_a_move_is_not_a_call_over():
    rows = _corpus_rows()
    assert rows[66]["acts"][0]["kind"] not in {"pitch", "confide", "call-over"}
    assert rows[145]["acts"][0]["kind"] != "call-over"


def test_a_remark_about_sleep_already_had_is_never_a_bed():
    """Row 118 ("I slept a little. ...") was read as bed and committed: no act of that row is a bed, and the reading's own rule says how they slept is no bed."""
    from src import reading_call
    assert all(a["kind"] != "bed" for a in _corpus_rows()[118]["acts"])
    assert "Saying how they slept, or how tired they are, is no bed" in str(reading_call.tool_schema())


def test_row_128_is_a_single_ask():
    assert _corpus_rows()[128]["acts"] == [{"kind": "ask"}]

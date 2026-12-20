"""ORW-1673: the cast progress samples (capped log, fields only), the COULD-NOT-RUN line, the report fields, and the winner record as booleans."""
import importlib.util, json, pathlib, tempfile
spec = importlib.util.spec_from_file_location("live_short", pathlib.Path(__file__).parent / "live_short.py")
ls = importlib.util.module_from_spec(spec); spec.loader.exec_module(ls)

RAW = {"phase": "authoring", "faces": 3, "total": 15, "facesRetrying": 1, "authored": 9, "readiness": {"stage": "faces", "done": 3, "total": 15, "pending": ["x", "y"]}}


def test_sample_keeps_fields_only():
    s = ls.cast_sample(RAW, 12)
    assert s == {"t": 12, "phase": "authoring", "faces": 3, "total": 15, "facesRetrying": 1, "readiness": {"stage": "faces", "done": 3, "total": 15, "pending": 2}}
    assert ls.cast_sample({"unreadable": "URLError"}, 4) == {"t": 4, "unreadable": "URLError"} and ls.cast_sample(None, 4)["unreadable"]


def test_log_is_capped_and_last_kept():
    st = {"last": None, "log": []}
    for i in range(ls.CAST_LOG_MAX + 25): ls.note_cast_progress({"t": i}, st)
    assert len(st["log"]) == ls.CAST_LOG_MAX and st["log"][-1] == {"t": ls.CAST_LOG_MAX + 24} and st["last"] == st["log"][-1]
    assert json.loads(ls.cast_last_line(st))["t"] == ls.CAST_LOG_MAX + 24
    assert ls.cast_last_line({"last": None, "log": []}) == ""


def test_report_json_carries_cast_progress():
    ls.CAST_PROGRESS.update(last=None, log=[])
    ls.note_cast_progress(ls.cast_sample(RAW, 3))
    with tempfile.TemporaryDirectory() as d:
        ls.write(d, [], [], "wall-clock limit")
        r = json.load(open(d + "/report.json"))
    assert r["cast_progress"]["readiness"]["stage"] == "faces" and len(r["cast_progress_log"]) == 1
    ls.CAST_PROGRESS.update(last=None, log=[])


def test_winner_record_is_boolean_from_state_or_view():
    st = {"winner": {"id": "a", "name": "Role A"}, "finished": True, "player": {"name": "Role A"}}
    assert ls.winner_fields(st, None) == {"winner_recorded": True, "winner_is_player": True, "finale_view": "not-read"}
    st = {"winner": "Role B", "player": {"name": "Role A"}}
    assert ls.winner_fields(st, {"winner": None})["winner_is_player"] is False
    assert ls.winner_fields(st, {"winner": None})["finale_view"] == "no-winner"
    r = ls.winner_fields({"player": {"name": "Role A"}}, {"winner": {"name": "Role A"}})
    assert r["winner_recorded"] and r["winner_is_player"] and r["finale_view"] == "winner"
    assert ls.winner_fields({}, None)["winner_recorded"] is False

"""ORW-258 (Ryne 2026-11-11: every event gets its own day): while the next event waits behind its night, the in-world header names the event that belongs to TODAY. The HOH day reads HOH,
not Nominations. Roles only."""
import importlib

ch = importlib.import_module("routes.chat_helpers")


def _state(phase, tod, today=None):
    ds = {"next": phase, "phase": "evening", "due": False, "minutesUntil": 700}
    if today:
        ds["todaysEvent"] = today
        ds["headerPhase"] = today  # ORW-775: the engine applies the rule and sends the header's phase
    return {"started": True, "week": 1, "phase": phase, "timeOfDay": tod, "daySchedule": ds}


def test_the_hoh_day_header_names_the_hoh_not_nominations():
    assert ch._format_game_moment(_state("nominations", "evening", today="hoh-competition")) == "Week 1 · HOH competition · Evening"


def test_on_its_own_day_the_header_names_the_event():
    assert ch._format_game_moment(_state("nominations", "evening")) == "Week 1 · Nominations · Evening"


def test_a_state_without_a_schedule_is_unchanged():
    s = {"started": True, "week": 2, "phase": "eviction", "timeOfDay": "night"}
    assert ch._format_game_moment(s) == "Week 2 · Eviction night · Night"


def test_orw479_the_header_says_early_morning_when_the_status_does():
    # ORW-479: 4:55am before the house wakes: the status has earlyMorning and the bubble header must agree with the HUD
    for tod in ("morning", "late-night"):
        s = {**_state("nominations", tod), "earlyMorning": True}
        assert ch._format_game_moment(s) == "Week 1 · Nominations · Early morning", tod
    # past the wake-up call the flag is absent: Morning stays Morning; other bands never become Early morning
    assert ch._format_game_moment(_state("nominations", "morning")) == "Week 1 · Nominations · Morning"
    assert ch._format_game_moment({**_state("nominations", "evening"), "earlyMorning": True}) == "Week 1 · Nominations · Evening"


def test_orw705_day_two_before_the_first_hoh_names_the_premiere_like_the_panel():
    # ORW-1393 / ORW-1162 (Coordinator ruling 12-03; amends PT-11/ORW-705): the engine's headerPhase is the one source for the stamp AND the panel; until the first HOH is called it is the premiere, not the comp hours away.
    s = _state("premiere", "morning")
    s["dayNumber"] = 2
    s["daySchedule"]["next"] = "hoh-competition"
    s["daySchedule"]["headerPhase"] = "premiere"
    assert ch._format_game_moment(s) == "Week 1 · Premiere · Morning"


def test_orw705_once_the_first_hoh_is_called_the_stamp_names_the_hoh():
    s = _state("premiere", "afternoon")
    s["dayNumber"] = 2
    s["daySchedule"]["next"] = "hoh-competition"
    s["daySchedule"]["due"] = True
    s["daySchedule"]["headerPhase"] = "hoh-competition"
    assert ch._format_game_moment(s) == "Week 1 · HOH competition · Afternoon"


def test_orw705_the_premiere_night_itself_still_reads_premiere():
    s = _state("premiere", "evening")
    s["dayNumber"] = 1
    s["daySchedule"]["next"] = "hoh-competition"
    assert ch._format_game_moment(s) == "Week 1 · Premiere · Evening"

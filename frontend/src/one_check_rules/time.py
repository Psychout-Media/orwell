"""One check, slice S6 (ORW-1249, TC-4.1 clock and part-of-day family): the pre-emission guard's time screens become rules of the one check. Each rule CALLS the guard's own screen over each
sentence, handing it the check's one snapshot (`status_in`, so nothing is read) and a `report` list (so nothing is stashed, logged as held, or re-grounded):

- `zero-clock`: a stated clock time in the narration while the house has no clocks (ORW-377);
- `clock-time`: "it's H:MM in the evening" that disagrees with the engine clock (ORW-355);
- `unbacked-morning`: the morning or the dead of night narrated against the engine clock (ORW-310, ORW-520);
- `unbacked-sleep`: the player falling asleep with no `turnIn` committed (ORW-1154);
- `house-awake`: the house up and greeting the player before the 8am wake, or morning light in the small hours (ORW-422, ORW-474).

All five enter in COUNT mode. While a rule counts, the guard keeps cutting its sentence exactly as before; once a rule is promoted to a finding, the guard leaves that sentence to the check
(`outcome.defers_to_check`). The pre-display clock, part-of-day and time-jump facts are findings already (S2); these rules overlap them on some sentences while both exist, and S13 retires the cuts.
Owner question open (ORW-1249): may a houseguest name a clock time in speech? Built meanwhile: a stated time inside quoted speech is counted only, never a finding."""
from __future__ import annotations

from src import one_check

ZERO = "zero-clock"
CLOCK = "clock-time"
MORNING = "unbacked-morning"
SLEEP = "unbacked-sleep"
AWAKE = "house-awake"
RULES = (ZERO, CLOCK, MORNING, SLEEP, AWAKE)
SPEECH = "zero-clock-in-speech"
_STATUS_KEYS = ("timeOfDay", "clockLabel", "earlyMorning", "asleep", "started")


def _status(snap) -> dict:
    """The fields the time screens read, from the check's snapshot (the same projection the screens' own clock read uses)."""
    s = snap if isinstance(snap, dict) else {}
    return {k: s[k] for k in _STATUS_KEYS if k in s}


def _sentences(text):
    from src.one_check_rules.outcome import _sentences as split
    return split(text)


def zero_hits(text, snap, ctx, speech=False):
    from routes import chat_helpers as ch
    from src.predisplay_check import _outside_quotes, quote_open_after
    out = []
    for i, off, s in _sentences(text):
        if not s.strip() or not ch.sentence_states_zero_clock_time(s):
            continue
        in_speech = not ch.sentence_states_zero_clock_time(_outside_quotes(s, quote_open_after(text[:off])))
        if in_speech == speech:
            out.append(one_check.Hit(i, (off, off + len(s)), s.strip(), key="part_of_day", source=("timeOfDay",)))
    return out


def _screened(screen, pre):
    async def fn(text, snap, ctx):
        from routes import chat_helpers as ch
        status = _status(snap)
        if not status:
            return []
        out = []
        for i, off, s in _sentences(text):
            if not s.strip() or not pre(ch)(s):
                continue
            seen: list = []
            await getattr(ch, screen)(ctx.owner, s, status_in=status, report=seen)
            if seen:
                out.append(one_check.Hit(i, (off, off + len(s)), s.strip(), key="part_of_day", source=("timeOfDay", "clockLabel")))
        return out
    return fn


clock_hits = _screened("screen_streamed_clock_time", lambda ch: ch._sentence_has_in_the_clock_claim)
morning_hits = _screened("screen_streamed_unbacked_morning", lambda ch: ch._sentence_has_unbacked_morning_claim)
sleep_hits = _screened("screen_streamed_unbacked_sleep", lambda ch: ch._sentence_has_unbacked_sleep_claim)
awake_hits = _screened("screen_streamed_house_awake", lambda ch: ch._sentence_has_house_awake_claim)


def register() -> None:
    one_check.register_rule(ZERO, "clock", zero_hits, mode=one_check.MODE_COUNT)
    one_check.register_rule(SPEECH, "clock", lambda t, s, c: zero_hits(t, s, c, speech=True), mode=one_check.MODE_COUNT)  # never promoted while the owner question is open
    one_check.register_rule(CLOCK, "clock", clock_hits, mode=one_check.MODE_COUNT)
    one_check.register_rule(MORNING, "part-of-day", morning_hits, mode=one_check.MODE_COUNT)
    one_check.register_rule(SLEEP, "part-of-day", sleep_hits, mode=one_check.MODE_COUNT)
    one_check.register_rule(AWAKE, "part-of-day", awake_hits, mode=one_check.MODE_COUNT)

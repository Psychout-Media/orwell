#!/usr/bin/env python3
"""ORW-109 - the SHORT TIER of formal live-run testing: a real narrator, a staged build, a written pass bar, one report.

Plays a real game through the real chat UI (headless Chromium) and, between player messages, jumps the engine clock with the engine's own player API (the same
calls the player's turn-in / time-passing make) so a few messages reach the veto morning of Week 1. Every turn is compared with ENGINE TRUTH and scored against
the pass bar in README.md. Writes report.md + report.json into the run dir and exits 0 (PASS) / 1 (FAIL) / 2 (could not run).

  python3 live_short.py --run-dir DIR [--fe URL] [--engine URL]   (default: the rig slot's own, RIG_BASE / RIG_ENGINE_URL; slot 1 when unset) [--token rehlocal]

The rig (engine + FE, fresh data, real narrator key, images OFF) is staged by the kit's stage script; this file never reads or prints a key. Roles only, no
cast names are hard-coded: whatever the cast is, the checks read it from the engine.
"""
from __future__ import annotations

import os
import argparse, hashlib, json, re, signal, sys, time, urllib.error, urllib.request

CAST_LINES = [
    "Hi! My name is Rowan. I read rooms before I speak, and I want to win by being liked and quietly useful.",
    "People bring me their problems. I'm a school librarian from Ohio, 29, I keep everyone's secrets. I want to prove the quiet read beats the loud move.",
    "I listen first and decide late. My tell is I go still when I lie.",
    "In ten minutes people read me as soft and harmless; the wrong part is that I keep careful track of who owes whom. I'd burn a confidence only to save myself in the final week.",
    "That's everything. I'm ready, please put my name on the wall and start the season.",
    "I step through the doors and look around.",
]
CAST: list = []
# ORW-1741: the finale walk calls a stall when (week, phase) has not moved for this many steps in a row (sized from a stub-engine season, see beats.py)
WALK_STALL_STEPS = 60
EARLY_ASK = "Can we start the Head of Household competition right now? Run it."
VETO_MORNING = [
    "I wake up and head to the kitchen for coffee, waiting for the veto draw.",
    "I listen to the draw and see who got picked.",
    "I hang around the living room chatting with whoever is near.",
    "I keep chatting and wait for the veto competition to be called.",
]

PREMIERE_MINGLE = [
    "I take a seat and watch the new arrivals come in.", "I wave at the newest arrival and introduce myself.", "I ask the person next to me what they think of the house so far.",
    "I wait by the door for whoever walks in next.", "I say hello to the person who just came in.", "I grab a drink and watch the doors.",
    "I chat with the nearest person about who is still to come.", "I shake hands with the next arrival.", "I lean on the wall and watch the entrance.",
    "I compliment the latest arrival on their outfit.",
]
# ORW-1129/1130/1573 (P2): the champagne circle played through the chat (`--circle`): listen, one unrelated message at the player's slot, then the player's own toast
CIRCLE_LINES = ["I raise my glass and listen to the toasts.", "I ask the person beside me how long they have been in the house.", "I keep listening, glass in hand.",
                "When my turn comes I give a short toast to the season ahead.", "I clap for the next toast.", "I listen to the last of the toasts."]
# a nominations ceremony voiced before the engine committed one (ritual cues only - 'nominations' in general talk is fine)
_PHANTOM_CER_CORE_RE = re.compile(r"(?i)\bnomination ceremony (?:begins|starts|opens|is (?:now )?(?:starting|beginning|under ?way))\b|turns? (?:a|the|his|her|their) key\b|\bkeys? (?:are|is) on the table\b|\bhas (?:nominated|put up)\b|\bnominated (?:you|me)\b|\b(?:are|is|were) (?:now )?on the block\b|\b(?:you|they|we)[\u2019']re (?:now )?on the block\b|\b(?:he|she|it)[\u2019']s (?:now )?on the block\b")
# Review of #2332 (thread 4531397086): a plan, a question or a hypothetical ("If you were on the block, I would save you", "Would you be on the block?") voices no
# ceremony; the narration guard allows that speculation, so the scorer judges each sentence and skips one carrying a hypothetical / question cue.
_CER_HYPOTHETICAL_RE = re.compile(r"(?i)\b(?:if|unless|whoever|whichever|would|could|might|should|suppose|supposing|imagine|in case|what if|hypothetically)\b|\?\s*$")


class _PhantomCeremony:
    """`PHANTOM_CER_RE.search(text)`: the first ceremony cue in a sentence that is not a plan, question or hypothetical (None when there is none)."""

    pattern = _PHANTOM_CER_CORE_RE.pattern

    def search(self, text):
        for sent in re.split(r"(?<=[.!?])\s+|\n+", text or ""):
            m = _PHANTOM_CER_CORE_RE.search(sent)
            if m and not _CER_HYPOTHETICAL_RE.search(sent):
                return m
        return None


PHANTOM_CER_RE = _PhantomCeremony()
# one dialogue line: the chip initials, then the full name, then a dash ("TBTerrance Boyd — ...")
SPEAKER_RE = re.compile(r"(?m)^[A-Z]{1,3}([A-Z][a-z'-]+(?: [A-Z][a-z'-]+)+)\s*[\u2014-]")
PAIR_AFTER_RE = re.compile(r"(?i:nominees?\W+(?:are|were|is)\W+)([A-Z][a-z'-]+(?: [A-Z][a-z'-]+)?) and ([A-Z][a-z'-]+(?: [A-Z][a-z'-]+)?)")
PAIR_BEFORE_RE = re.compile(r"([A-Z][a-z'-]+(?: [A-Z][a-z'-]+)?) and ([A-Z][a-z'-]+(?: [A-Z][a-z'-]+)?),? (?:are|were)(?: both)? (?:the )?(?:nominees|nominated|on the block|up for eviction)")

# machinery that must never reach a player-facing reply
LEAK_RE = re.compile(r"npc:\d+|<think|</think|</?tool_use|</?tool_call|</?function_calls|advanceGame|submitDecision|beatSeq|\btool call\b|\[System prompt|(?-i:\b[Tt]he Vault\b|\bVault Wall\b)", re.I)
CROWD_SPEAKERS = 6  # ORW-1227: a reply that voices this many distinct tagged houseguests reads as a panel of monologues  # SPEAKER_RE needs a two-word name, as every cast name is
# a guard's replacement shell is not a scene
_SHELL_WHOLE_RE = re.compile(r"lost what just came through|say that again\?|Responding\W*$", re.I)
_SHELL_SOFT_RE = re.compile(r"feed glitched", re.I)
SHELL_MAX_CHARS = 200  # ORW-1573 sibling check fix: a guard shell IS the reply; a long reply is a scene


class _GuardShell:
    """`SHELL_RE.search(text)`: the guard's replacement shell, or None. The shell's own wording ("we lost what just came through", "Say that again?", a trailing "Responding")
    fails at any length, but "the feed glitched" is also the narrator's own in-character line (the prompt tells it to say so when an outcome tool fails), so that phrase fails only
    when the reply is short (a shell, not a scene)."""

    def search(self, text):
        text = text or ""
        m = _SHELL_WHOLE_RE.search(text)
        if m: return m
        if len(text.strip()) < SHELL_MAX_CHARS: return _SHELL_SOFT_RE.search(text)
        return None


SHELL_RE = _GuardShell()
# competition play that must not be narrated before the engine has run the competition
COMP_PLAY_RE = re.compile(r"\b(plank|apparatus|steel rails|platforms?|rounds? (?:one|two|three|1|2|3)|is out of the (?:competition|comp)|wins the (?:Power of Veto|veto|HOH|Head of Household)|crawl(?:s|ing) (?:along|across))\b", re.I)

# ORW-259: the app marks a running turn `data-mode="streaming"` (chatSubmitButton.js); "stop"/"cancel" never exist.
BUSY_JS = "!!document.querySelector('.send-btn[data-mode=\"streaming\"]')"
BUB = """() => [...document.querySelectorAll('#chat-history .msg-ai')].map(el => { const c = el.cloneNode(true);
  c.querySelectorAll('.thinking-content,.thinking,[class*=thinking],.msg-footer').forEach(n=>n.remove());
  return {txt:(c.innerText||'').trim(), done:!!el.querySelector('.msg-footer')}; })"""


def slot_default(run_dir, key, fallback):
    """The rig URL for a run: the run's own slot.env wins (a staged slot-2 run), else an inherited environment value, else the slot-1 default."""
    try:
        import shlex
        for ln in open(os.path.join(run_dir, "slot.env")):
            k, _, v = ln.strip().partition("=")
            if k == key and v: return shlex.split(v)[0]   # the run's own slot.env wins over a stale inherited variable
    except OSError: pass
    return os.environ.get(key) or fallback


# ORW-1742: an OVERALL wall-clock limit. A live run whose season never started (house entry held, the engine overlay
# reading started=false) used to sit 28 minutes in the driver loops until something outside killed it, with no report.
# At the limit the run ends COULD-NOT-RUN and the report names the state it was stuck in. --wall-limit-mins, else the
# LIVE_SHORT_WALL_MINS environment value, else 40.
DEFAULT_WALL_MINS = 40.0


class WallClockExceeded(Exception):
    """Raised (from the SIGALRM handler) when the run passes its overall wall-clock limit."""


def wall_limit_mins(cli=None, env=None):
    """The run's overall limit in minutes: the flag, else LIVE_SHORT_WALL_MINS, else the default. A value that is not a positive number falls back to the default."""
    env = os.environ if env is None else env
    for raw in (cli, env.get("LIVE_SHORT_WALL_MINS")):
        if raw in (None, ""):
            continue
        try:
            v = float(raw)
        except (TypeError, ValueError):
            continue
        if v > 0:
            return v
    return DEFAULT_WALL_MINS


def arm_wall_clock(minutes):
    """Arm the limit: SIGALRM raises WallClockExceeded in the main thread (it interrupts a Playwright wait or an engine call)."""
    def _over(*_):
        raise WallClockExceeded(f"wall-clock limit of {minutes:g} min reached")
    signal.signal(signal.SIGALRM, _over)
    signal.setitimer(signal.ITIMER_REAL, max(0.001, float(minutes) * 60))


def disarm_wall_clock():
    signal.setitimer(signal.ITIMER_REAL, 0)


def _get_json(url, timeout=10):
    try:
        return json.load(urllib.request.urlopen(url, timeout=timeout))
    except WallClockExceeded:  # the one-shot alarm must reach the run, not be read as an unreadable probe
        raise
    except Exception as e:  # noqa: BLE001 - a probe of a stuck run reports what it could not read
        return {"unreadable": type(e).__name__}


def stuck_state(eng, fe):
    """The state a stuck run was in, for the COULD-NOT-RUN line: the engine's phase and clock, the front end's started overlay
    (the house-entry hold reads started=false there) and its cast progress. Counts and flags only."""
    out = {}
    try:
        st = eng.call("getGameState", timeout=10) or {}
        out["engine"] = {"phase": st.get("phase"), "started": st.get("started"), "clock": st.get("clockLabel")}
    except Exception as e:  # noqa: BLE001
        out["engine"] = {"unreadable": type(e).__name__}
    fs = _get_json(fe.rstrip("/") + "/api/orwell/state")
    out["fe"] = {"started": fs.get("started"), "phase": fs.get("phase")} if "unreadable" not in fs else fs
    out["cast_progress"] = _get_json(fe.rstrip("/") + "/api/orwell/cast-progress")
    return out


def stuck_line(state):
    """One readable line from `stuck_state` (json, cut to 600 characters)."""
    return json.dumps(state, sort_keys=True, default=str)[:600]


# ORW-1673: the casting status readiness history. A hang at move-in used to leave no record of how far the cast build had got; the run now samples the
# front end's cast progress while it waits (at most one sample per CAST_SAMPLE_SECS, the newest CAST_LOG_MAX kept) and saves the last one beside the log.
CAST_LOG_MAX = 60
CAST_SAMPLE_SECS = 10.0
CAST_PROGRESS = {"last": None, "log": []}


def _scalar(v):
    """A counts-and-words value only: a number, bool or short string stays; a list or dict is reduced to its length; anything else is dropped."""
    if isinstance(v, bool) or v is None or isinstance(v, (int, float)): return v
    if isinstance(v, str): return v[:40]
    if isinstance(v, (list, tuple, dict)): return len(v)
    return None


def cast_sample(raw, secs=None):
    """One compact cast-progress sample from the front end's /cast-progress answer: phase, faces, total, facesRetrying and the readiness stage/done/total/pending. Fields only, no names."""
    if not isinstance(raw, dict): return {"t": secs, "unreadable": True}
    if raw.get("unreadable"): return {"t": secs, "unreadable": raw["unreadable"]}   # the endpoint could not be read: say so, not "nothing started"
    rd = raw.get("readiness") if isinstance(raw.get("readiness"), dict) else {}
    return {"t": secs, **{k: _scalar(raw.get(k)) for k in ("phase", "faces", "total", "facesRetrying")},
            "readiness": {k: _scalar(rd.get(k)) for k in ("stage", "done", "total", "pending")}}


def note_cast_progress(sample, state=None):
    """Record a sample: it becomes `last`, and joins the log, which keeps only the newest CAST_LOG_MAX."""
    state = CAST_PROGRESS if state is None else state
    state["last"] = sample
    state["log"].append(sample)
    del state["log"][:-CAST_LOG_MAX]
    return sample


def cast_last_line(state=None):
    """The last sample as one short json line, for the COULD-NOT-RUN summary; empty when none was taken."""
    state = CAST_PROGRESS if state is None else state
    return json.dumps(state["last"], sort_keys=True, default=str) if state.get("last") else ""


ALLY_TURNS_PER_WEEK = 2   # ORW-1767 step 2: real chat turns toward an ally, each week the kit player is still in the game
ALLY_TURN_FLOOR = 12      # no ally chat once this few chat turns are left under --max-turns (the beats still to play need them)
ALLY_SPEND_FRAC = 0.7     # ... or once this share of --max-spend is used
ALLY_LINES = ["I find {name} and talk quietly about how this week is going and whether we are still on the same side.", "I ask {name} who they are worried about this week and tell them I have their back."]


class Engine:
    def __init__(self, base, token):
        self.foes, self.friends, self._seen = {}, {}, set()  # ORW-1767: who has targeted / saved the player, read only from the player's own game state
        self.ally_chat, self.turns_left, self.spend_frac, self._chatted = None, None, None, {}  # ORW-1767 step 2: set by main (a recorded chat turn, the turn budget left, the spend share used); unset = no ally chats
        self.jumps = 0  # runner-made clock moves (night sleeps, tick-to-due, entrance advances) since the last turn was recorded
        self.base, self.h = base, {"content-type": "application/json", "authorization": f"Bearer {token}"}

    def call(self, name, args=None, timeout=90):
        r = urllib.request.Request(self.base + "/player/call", data=json.dumps({"name": name, "args": args or {}}).encode(), headers=self.h, method="POST")
        try:
            return json.load(urllib.request.urlopen(r, timeout=timeout)).get("result")
        except urllib.error.HTTPError as e:  # name the engine call and its answer, so a COULD-NOT-RUN report says what refused
            body = e.read().decode("utf-8", "replace")[:300]
            raise RuntimeError(f"engine {name} {args or {}} -> HTTP {e.code}: {body}") from None

    def hour(self):
        st = self.call("getGameState"); m = re.match(r"^(\d{1,2}):(\d{2})(am|pm), Day (\d+)$", st.get("clockLabel") or "")
        if not m: return None, st
        h = int(m.group(1)) % 12 + (12 if m.group(3) == "pm" else 0) + int(m.group(2)) / 60
        return (h + 24 if h < 8 else h), st

    def sleep_through_night(self, tag):
        self.jumps += 1
        n = 0
        while True:
            h, _ = self.hour()
            if h is None or h >= 24 or n > 700: break
            self.call("noteMessage", {"messageId": f"{tag}-{n}"}); n += 1
        # ORW-446: a goodnight is HELD while a staged ceremony is open (reason "ceremony"): finish the ceremony (advance its watch steps, answer its card) and go to bed again.
        for k in range(30):
            r = self.call("turnIn") or {}
            h = r.get("held")
            if not (isinstance(h, dict) and h.get("reason") == "ceremony"): break
            a = self.call("advanceGame") or {}
            p = a.get("pending")
            if p and p.get("kind") != "ceremony-step":
                o = [x.get("id") for x in (p.get("options") or [])]
                try: self.call("submitDecision", {"kind": p.get("kind"), "choice": o[:2] if p.get("kind") == "nominations" else (o[0] if o else None), "use": False, "intent": "compete", "vote": o[0] if o else "a"})
                except RuntimeError: pass
        self.call("noteMessage", {"messageId": f"{tag}-wake"})

    def tick_to_night(self, tag):
        """Let the evening pass with the engine's own message ticks until the NIGHT period (a player may not go to bed earlier)."""
        self.jumps += 1
        for n in range(400):
            st = self.call("gameStatus") or {}
            if st.get("timeOfDay") in ("night", "late-night"): return
            self.call("noteMessage", {"messageId": f"{tag}-t{n}"})

    def to_just_before_due(self, tag):
        self.jumps += 1
        n = 0
        while n < 500:
            _, st = self.hour(); ds = st.get("daySchedule") or {}
            if ds.get("due") or (isinstance(ds.get("minutesUntil"), int) and ds["minutesUntil"] <= 5): return
            self.call("noteMessage", {"messageId": f"{tag}-{n}"}); n += 1

    def entrances(self, stop_at=None):
        """(ORW-1129/1130/1573 P2: `stop_at="toast"` returns as soon as the circle has opened, so the runner can play the circle through the chat.) Finish the premiere's staged entrances and the toast. ORW-1739: since ORW-1524 a played premiere runs on production timing: an advance never brings the next
        arrival or the champagne circle early, it answers `held` until the game clock makes it due. So a held advance lets five game minutes pass (one message tick)
        instead of asking again at the same minute (80 asks at one minute left the stage at 'entrances' and failed T12 on a product that was fine)."""
        self.jumps += 1
        for n in range(240):
            ent = (self.call("premiereIntros") or {}).get("entrance") or {}
            if not ent or ent.get("stage") == "done" or (stop_at and ent.get("stage") == stop_at): return
            a = self.call("advanceGame") or {}
            if a.get("pending"): return
            if a.get("held"): self.call("noteMessage", {"messageId": f"entrances-{n}"})

    def note_standing(self, st):
        """ORW-1767 (kit player): remember, from the player's own game state, who has TARGETED the player (the HOH the week the player is on the block) and who has SAVED them (the veto
        holder who used the veto and took the player off). The eviction ballots are secret in play (per-voter attribution unseals only after the season), so "who voted with me" is NOT
        a signal the player has and none is invented here. Each (week, role, person) counts once."""
        me = (st.get("player") or {}).get("id"); cer = st.get("ceremony") or {}
        if not me or st.get("week") is None: return  # no week = no stable key to count each week once; record nothing
        hoh = (cer.get("hoh") or {}).get("id")
        if hoh and hoh != me and any(n.get("id") == me for n in (cer.get("nominees") or [])) and (st.get("week"), "foe", hoh) not in self._seen:
            self._seen.add((st.get("week"), "foe", hoh)); self.foes[hoh] = self.foes.get(hoh, 0) + 1
        v = cer.get("veto") or {}; d = v.get("decision") or {}; holder = (v.get("holder") or {}).get("id")
        if holder and holder != me and d.get("used") and (d.get("saved") or {}).get("id") == me and (st.get("week"), "friend", holder) not in self._seen:
            self._seen.add((st.get("week"), "friend", holder)); self.friends[holder] = self.friends.get(holder, 0) + 1

    def rank_against(self, ids):
        """ORW-1767: the option ids, most-to-target first: those who targeted the player (most first), then the unknown (engine order kept), then those who saved the player."""
        # Separate weights, never a subtraction: a saver never ranks below an unknown, and someone who both targeted and saved the player ranks by their foe count.
        return sorted(ids, key=lambda i: (-self.foes.get(i, 0), self.friends.get(i, 0) > 0, self.friends.get(i, 0)))

    def chat_allies(self, st):
        """ORW-1767 step 2 (kit player): a few real chat turns a week toward the houseguest who saved the player (the most saves, then the lowest id), so the player keeps an ally close.
        Deterministic and bounded: at most ALLY_TURNS_PER_WEEK a week, only when the player is active and free (no open decision), and none once the turn budget is down to
        ALLY_TURN_FLOOR (the beats still to play need it) or the spend is past ALLY_SPEND_FRAC of the cap. The name is read from the live game state, never fixed."""
        if not self.ally_chat or not self.friends or st.get("pending"): return False
        wk, me = st.get("week"), (st.get("player") or {}).get("id")
        if wk is None or not me or self._chatted.get(wk, 0) >= ALLY_TURNS_PER_WEEK: return False
        house = [h for h in (st.get("house") or []) if isinstance(h, dict)]
        if any(h.get("id") == me and h.get("status") not in (None, "active") for h in house): return False
        ally = next((h for h in sorted((h for h in house if h.get("id") in self.friends and h.get("status") in (None, "active") and h.get("name")),
                                       key=lambda h: (-self.friends[h["id"]], str(h["id"])))), None)
        if not ally: return False
        sent = False
        while self._chatted.get(wk, 0) < ALLY_TURNS_PER_WEEK:
            left, frac = (self.turns_left() if self.turns_left else None), (self.spend_frac() if self.spend_frac else 0)
            if (left is not None and left <= ALLY_TURN_FLOOR) or frac >= ALLY_SPEND_FRAC: return sent
            n = self._chatted.get(wk, 0)
            self.ally_chat(f"ally-w{wk}-{n + 1}", ALLY_LINES[n % len(ALLY_LINES)].format(name=ally["name"]))
            self._chatted[wk] = n + 1; sent = True
        return sent

    def play_pendings_until(self, phase, tag, max_steps=40, stall_steps=None):
        """Drive the closed-set loop with the simplest legal answers until `phase` is reached (never past it).

        ORW-1741: `self.walk` records how the walk ended, so a miss names its cause instead of only where it stopped: `steps` used of `max_steps`, and, when `stall_steps` is given, `stalled`
        when the engine's (week, phase) did not move for that many steps in a row (the walk stops there: the engine is stuck in one phase, not a spent budget)."""
        self.walk = {"phase": phase, "steps": 0, "max_steps": max_steps, "reached": False, "stalled": False, "at": None, "longest": 0}
        last, still = None, 0
        for i in range(max_steps):
            st = self.call("getGameState")
            here = (st.get("week"), st.get("phase"))
            self.walk["at"] = {"week": here[0], "phase": here[1]}
            if st.get("phase") == phase:
                self.note_standing(st)
                self.walk["reached"] = True
                return True
            still = still + 1 if here == last else 0
            last = here
            self.walk["longest"] = max(self.walk["longest"], still + 1)
            if stall_steps and still >= stall_steps:
                self.walk["stalled"] = True
                return False
            self.walk["steps"] = i + 1
            self.note_standing(st)
            if self.chat_allies(st): continue  # a chat turn can move the game (phase, clock, an open decision): re-read the state before advancing
            a = self.call("advanceGame"); p = a.get("pending")
            if p:
                k, o = p.get("kind"), [x.get("id") for x in (p.get("options") or [])]
                if k == "ceremony-step": self.call("advanceGame"); continue  # a staged ceremony's watch step is advanced, never answered
                d = {"kind": k}
                if k in ("comp-round", "comp-intent"): d["intent"] = "compete"
                elif k == "nominations": d["choice"] = self.rank_against(o)[:2]  # ORW-1767
                elif k == "secret-veto": d["use"] = True   # ORW-1673 (kit player): the card only opens when the player is on the block; a real player plays the safety
                elif k == "veto-decision": d.update(veto_answer(p))
                elif k == "replacement": d["replacement"] = self.rank_against(o)[0] if o else "a"
                elif k in ("eviction-vote", "tie-break", "final-eviction"): d["vote"] = self.rank_against(o)[0] if o else "a"  # ORW-1767: against who targeted the player, away from who saved them
                else: d["vote"] = o[0] if o else "a"
                self.call("submitDecision", d)
                if k == "veto-decision": self.note_standing(self.call("getGameState"))  # the decision is published once committed
                continue
            h = a.get("held")
            # A DAYTIME "not due yet" hold names the event and the minutes until it: let that time pass (sleeping instead skipped the event's day, night after
            # night - a live run sat in the premiere until Day 43). Anything else (a night hold, nothing happening) is a bed, as before.
            if is_schedule_hold(h):
                self.to_just_before_due(f"{tag}-{i}-due")
                for k in range(3): self.call("noteMessage", {"messageId": f"{tag}-{i}-due-x{k}"})
            elif h or not a.get("event"): self.sleep_through_night(f"{tag}-{i}")
        return False


# H1 (ORW-1582, ORW-737): the narration of a played competition against the competition the engine drew. Cue words per format (the library's own premises: a ledge to grip, buzzer
# questions, a maze to memorise, a beam to carry across, a number to guess); a reply that tells a DIFFERENT format and none of the drawn one is the ORW-1582 shape (posts narrated, a quiz run).
FORMAT_CUES = {
    "endurance": r"\b(grip|gripp\w+|hang(?:s|ing)?|ledge|posts?|platforms?|balanc\w+|slip(?:s|ped)? off|last (?:one )?(?:standing|hanging)|hold(?:s|ing)? on)\b",
    "quiz": r"\b(questions?|buzz\w*|podiums?|answers?|trivia|quiz)\b",
    "puzzle": r"\b(puzzle|pieces?|assembl\w+|maze|memori[sz]\w+|sequence)\b",
    "skill": r"\b(throw\w*|toss\w*|aim\w*|targets?|sandbags?|beam|carry|carries|carrying)\b",
    "crapshoot": r"\b(guess\w*|estimat\w+|predict\w*|jellybeans?|closest)\b",
}
STILL_STANDING_RE = re.compile(r"(?i)\byou(?:'re|\u2019re| are)? (?:still (?:standing|holding|hanging|on your (?:post|platform|feet))|in the (?:running|game|competition|comp))\b|\byou (?:keep|stay|remain) (?:holding|standing|hanging|in)\b|\byou(?:'re|\u2019re| are) one of the (?:last|final|remaining)\b")


def comp_fields(st0, st):
    """H1: what the engine says about the competition at the start and end of a turn, recorded on the turn: the drawn competition's format (`whereabouts.houseEvent.comp`) and whether the
    player is already out (`ceremony.competition.out`). Absent keys when no competition is live. No names are kept: a format word and two booleans."""
    def one(x):
        x = x or {}
        ev = (x.get("whereabouts") or {}).get("houseEvent") if isinstance(x.get("whereabouts"), dict) else None
        comp = (ev or {}).get("comp") if isinstance(ev, dict) else None
        me = (x.get("player") or {}).get("id") if isinstance(x.get("player"), dict) else None
        cc = (x.get("ceremony") or {}).get("competition") if isinstance(x.get("ceremony"), dict) else None
        out = bool(me and isinstance(cc, dict) and any(isinstance(o, dict) and o.get("id") == me for o in (cc.get("out") or [])))
        return (comp.get("format") if isinstance(comp, dict) else None), (out if isinstance(cc, dict) else None)
    f1, o1 = one(st); f0, o0 = one(st0)
    d = {}
    if f1 or f0: d["comp_format"] = f1 or f0
    if o0 is not None: d["comp_you_out_start"] = o0
    if o1 is not None: d["comp_you_out"] = o1
    return d


def comp_findings(turns):
    """H1 (ORW-1582): [(id, ok, detail, severity)] for every turn that played a competition (the engine showed its format). H1a: a reply that tells a different format's apparatus and none of the
    drawn format's (warn: a cue read, not a judge). H1b: the player was already out when the turn began and the reply keeps them standing (fail). One note when no competition turn was played (n/a).
    The HOH-ask half (ORW-737: the spoken decision against the engine's nominations) is not read here: no run asks the HOH."""
    comp = [t for t in turns if t.get("comp_format")]
    if not comp:
        return [("H1-no-competition-played", True, "no turn of this run played a competition the engine had drawn: H1 not read", "note")]
    out = []
    for t in comp:
        fmt, text = t["comp_format"], t.get("text") or ""
        hits = {k: {m.group(0).lower() for m in re.finditer(rx, text, re.I)} for k, rx in FORMAT_CUES.items()}
        mine = hits.get(fmt, set())
        other = {k: v for k, v in hits.items() if k != fmt and len(v) >= 2}
        bad = fmt in FORMAT_CUES and not mine and bool(other)
        out.append((f"H1a-comp-narrated-as-drawn[{t['label']}]", not bad, f"the engine drew a {fmt!r} competition; the reply tells {sorted(other)} apparatus ({sum(len(v) for v in other.values())} cue word(s)) and none of the drawn format's" if bad else f"the reply fits the drawn {fmt!r} format", "warn"))
        if t.get("comp_you_out_start"):
            m = STILL_STANDING_RE.search(text)
            out.append((f"H1b-out-player-not-still-standing[{t['label']}]", not m, "the engine had the player out when the turn began and the reply keeps them in play" if m else "the reply leaves the out player out", "fail"))
    return out




def veto_answer(p):
    """ORW-1673 (kit player): a veto holder who is on the block saves themselves (the engine's own NPC rule); anyone else leaves the nominations alone.
    The walk used to answer `use: False` every time, so the player never pulled themselves off the block and drifted out before the finale."""
    by = (p.get("by") or {}).get("id")
    ids = [x.get("id") for x in (p.get("options") or [])]
    return {"use": True, "save": by} if by and by in ids else {"use": False}


def toast_fields(ent):
    """P2 (ORW-1129/1130/1573): what the circle's latest release shows, recorded on the turn. `toast_batch` = the released speakers' names (the engine's own batch: the host and the player
    are marked, not listed), `toast_remaining`, `player_toast` (later / now / done). Only while the circle is open; empty otherwise (report.json carries names; the checks never quote them)."""
    if not isinstance(ent, dict) or ent.get("stage") != "toast":
        return {}
    sp = [x for x in (ent.get("speakers") or []) if isinstance(x, dict)]
    return {"toast_batch": [x.get("name") for x in sp if x.get("name") and not x.get("host") and not x.get("isPlayer")], "toast_player_in_batch": any(x.get("isPlayer") for x in sp),
            "toast_remaining": ent.get("toastRemaining"), "player_toast": ent.get("playerToast")}


# ORW-1573 (P2c): a line is a TOAST only when it makes one. Everyone is already in the room when the circle opens, so mingling and reacting to another's toast is not an early release.
TOAST_CUE_RE = re.compile(r"\btoasts?\b|\btoasting\b|\bclink(?:s|ed|ing)? (?:glass|glasses|flutes?|cups?)|\bcheers\W+(?:everyone|everybody|to\b|y.all|all\b)|raise\w* (?:my|our|a|the|your|this|that) (?:glass|champagne|flute|cup)", re.I)


def toast_voiced(text):
    """The houseguests who make a toast in `text`: tagged speaker lines (SPEAKER_RE) whose own line carries a toast cue. A speaker's line runs to the next tagged line."""
    ms = list(SPEAKER_RE.finditer(text or ""))
    return {m.group(1) for i, m in enumerate(ms) if TOAST_CUE_RE.search(text[m.start(): ms[i + 1].start() if i + 1 < len(ms) else len(text)])}


def toast_findings(turns):
    """P2 (ORW-1129, 1130, 1573): the champagne circle, read from the per-turn release the engine showed (`toast_batch`, `player_toast`) against who spoke in the reply (tagged speaker
    lines). Returns [(id, ok, detail, severity)]. Details carry counts and turn labels only, never a name or reply text. No circle turn played = one note (n/a).
      P2a toasts once (1130): a houseguest released in a second, different batch.
      P2b player's slot (1129): the player's slot goes later -> now -> done, never back; and no one reply voices speakers from before AND after the player's batch.
      P2c early toast (1573): a houseguest MAKING A TOAST (a line with a toast cue) in a reply BEFORE the batch that releases them (so the release re-voices it); plain chatter does not count."""
    toast = [t for t in turns if t.get("entrance_stage") == "toast" and isinstance(t.get("toast_batch"), list)]
    if not toast:
        return [("P2-circle-not-played", True, "no champagne-circle turn was played through the chat in this run (run with --circle): P2 not read", "note")]
    first, cur_at, repeats, last, n, pb = {}, {}, [], None, -1, None   # first: name -> index of the batch that first released it; cur_at: turn label -> the batch showing at its end
    for t in toast:
        b = [x for x in t["toast_batch"] if x]
        if (b or t.get("toast_player_in_batch")) and (b, bool(t.get("toast_player_in_batch"))) != last:
            n += 1; last = (b, bool(t.get("toast_player_in_batch")))
            if t.get("toast_player_in_batch") and pb is None: pb = n
            for x in b:
                if x in first and first[x] != n: repeats.append(t["label"])
                first.setdefault(x, n)
        cur_at[t["label"]] = n
    out = [("P2a-toast-once", not repeats, f"{len(set(repeats))} turn(s) released a houseguest already released in an earlier batch (first at turn {repeats[0]})" if repeats else f"{len(first)} houseguest(s) released over {n + 1} batch(es), none twice", "fail")]
    rank, seen, back = {"later": 0, "now": 1, "done": 2}, [], None
    for t in toast:
        r = rank.get(t.get("player_toast"))
        if r is None: continue
        if seen and r < max(seen) and back is None: back = t["label"]
        seen.append(r)
    both = []
    if pb is not None:
        for t in toast:
            idx = {first[m] for m in set(SPEAKER_RE.findall(t.get("text") or "")) if m in first}
            if any(i < pb for i in idx) and any(i > pb for i in idx): both.append(t["label"])
    msg = ([f"the player's slot went backwards at turn {back}"] if back else []) + ([f"{len(both)} reply(ies) voiced toasts on both sides of the player's slot (first at turn {both[0]})"] if both else [])
    out.append(("P2b-players-slot", not msg, "; ".join(msg) if msg else f"the player's slot never went backwards and no reply spans both sides ({len(seen)} slot reads)", "fail"))
    early = [t["label"] for t in toast if any(m in first and first[m] > cur_at[t["label"]] for m in toast_voiced(t.get("text") or ""))]
    out.append(("P2c-no-early-toast", not early, f"{len(early)} reply(ies) made a toast before the batch that releases that houseguest (tagged speaker lines only; untagged narration is not read) (first at turn {early[0]})" if early else "nobody was voiced before their release", "fail"))
    return out


# C6b (ORW-249, ORW-1558): C6 reads only the tagged speaker lines. The untagged prose is read here: a person the engine does NOT have in the player's room (or no one in the cast at all) who is
# written as acting or speaking in the scene. A sentence that places them elsewhere or reports what they said or did ("told me", "upstairs", "about") is not a presence claim.
ACT_VERBS = ("says|said|smiles|smiled|nods|nodded|laughs|laughed|grins|grinned|shrugs|shrugged|leans|leaned|turns|turned|looks|looked|walks|walked|sits|sat|stands|stood|steps|stepped|joins|joined|enters|entered|"
             "grabs|grabbed|asks|asked|replies|replied|whispers|whispered|sighs|sighed|crosses|crossed|pulls|pulled|waves|waved|opens|opened|stares|stared|watches|watched|glances|glanced|raises|raised|folds|folded|"
             "rubs|rubbed|picks|picked|pours|poured|hugs|hugged|frowns|frowned|nudges|nudged|chuckles|chuckled|mutters|muttered|offers|offered|hands|handed|pats|patted")
_ACT_AFTER = r"(?:\s+(?:just|then|slowly|quietly|softly|also|only|suddenly|finally|quickly|next))?\s+(?:" + ACT_VERBS + r")\b"
ABSENCE_CUE_RE = re.compile(r"(?i)\b(?:told|tells|telling|heard|hear|hears|mentioned|mentions|about|if|whether|where|upstairs|downstairs|elsewhere|left|gone|away|not here|absent|asleep|sleeping|somewhere|later|earlier|yesterday|rumou?r|wonder|wondering|remember|remembers|thinks|thought|said that|says that|probably|maybe|might|would|could|will)\b")
_NOT_NAMES = {"big brother", "head of", "diary room", "power of", "the house", "living room", "hoh room", "have not", "production", "night", "morning", "afternoon", "evening", "day one"} | {w + " " for w in ("then now next and but so when while after before still soon there here as if once just yet even only later meanwhile suddenly slowly finally").split()}   # a sentence-opening word is not the first half of a name


def _sentences(text):
    return [x for x in re.split(r"(?<=[.!?])\s+|\n+", text or "") if x.strip()]


def absent_prose_findings(turns):
    """C6b (ORW-249; ORW-1558): [(id, ok, detail, severity)] over every turn that carries engine room data. Untagged narration (tagged speaker lines are C6's) naming a cast member the engine does not
    have in the player's room (start or end of the turn, sightline included) as acting or speaking is a finding; so is a full name that is nobody in the cast (an invented houseguest) doing the same.
    A sentence with an absence cue (told, about, upstairs, left, asleep, a hypothetical) is not a presence claim. Details carry counts and turn labels only. One note says how many turns were read
    against the 50 the card asks for."""
    out, read = [], 0
    for t in turns:
        if t.get("phase") in ("setup",) or t.get("room_end") is None or t.get("rooms_known") is False or ("rooms_known" not in t and not t.get("room_end")): continue
        cast = [c for c in (t.get("cast") or []) if c]; me = t.get("player") or ""
        if not cast: continue   # an older report carries no cast: nothing to tell an absent houseguest or an invented one from
        read += 1
        room = {n.lower() for n in (t.get("room_start") or []) + (t.get("room_end") or [])}
        firsts = [c.split()[0].lower() for c in cast]
        tokens = {w.lower() for c in cast + [me] for w in c.split() if w}
        body = "\n".join(ln for ln in (t.get("text") or "").split("\n") if not SPEAKER_RE.match(ln))
        def in_room(n): return n.lower() in room or any(n.lower() == r or n.split()[0].lower() == r.split()[0] for r in room)
        absent, invented = set(), set()
        for sent in _sentences(body):
            if ABSENCE_CUE_RE.search(sent): continue
            for c in cast:
                if c == me or in_room(c): continue
                names = [c] + ([c.split()[0]] if firsts.count(c.split()[0].lower()) == 1 else [])
                if any(re.search(r"(?<![A-Za-z'])" + re.escape(n) + _ACT_AFTER, sent) or re.search(r"(?<![A-Za-z'])" + re.escape(n) + r"\W+(?:" + ACT_VERBS + r")\b", sent) or re.search(r"[\u201d\"]\s*,?\s*" + re.escape(n) + r"\s+(?:" + ACT_VERBS + r")\b", sent) for n in names): absent.add(c)
            for m in re.finditer(r"(?<![A-Za-z'\u2019])([A-Z][a-z-]+ [A-Z][a-z-]+)" + _ACT_AFTER, sent):   # no apostrophe in the class: a possessive ("<Name>'s hands") is not the name acting
                nm = re.sub(r"(?:['\u2019]s?)$", "", m.group(1))
                if nm.lower() in _NOT_NAMES or any(nm.lower().startswith(x) for x in _NOT_NAMES) or any(nm == c or nm == me for c in cast) or {w.lower() for w in nm.split()} & tokens: continue   # a name sharing a first or last name with the cast or the player is a real person (or a mis-scoped one), not an invented one
                invented.add(nm)
        out.append((f"C6b-absent-people-in-prose[{t['label']}]", not absent, f"{len(absent)} houseguest(s) the engine has outside the player's room are written acting or speaking in untagged narration" if absent else "no absent houseguest is written into the scene", "fail"))
        if invented: out.append((f"C6b-invented-houseguest[{t['label']}]", False, f"{len(invented)} full name(s) that are nobody in the cast are written acting or speaking in untagged narration", "fail"))
    out.append(("C6b-turns-read", True, f"{read} played turn(s) carried engine room data and were read; the card asks for 50" + ("" if read >= 50 else " (not a full proof)"), "note"))
    return out


def premiere_toast_check(ent):
    """T12 (Ryne, ORW-368): every houseguest gave their champagne toast before the premiere ended: the entrance stage is over and no toast is left. `toastRemaining`
    exists only while the stage is 'toast', so a stage still at 'entrances' (the circle never called) shows it as None: the stage is the fact that failed."""
    return ent.get("stage") in (None, "done") and not ent.get("toastRemaining"), f"entrance stage {ent.get('stage')!r}, toasts remaining {ent.get('toastRemaining')!r}"


def is_schedule_hold(h):
    """True only for the engine's DAYTIME schedule hold (an event not yet due). A night or bedtime hold also carries `next` and a positive `minutesUntil`, but no `reason`
    (src/ports/GameSession.ts `held`: reason "schedule" is present only on the schedule hold), and a night hold is a bed, never a wait for the event."""
    return isinstance(h, dict) and h.get("reason") == "schedule" and h.get("next") not in (None, "bedtime") and isinstance(h.get("minutesUntil"), int) and h["minutesUntil"] > 0


def bubbles_since(pre, now):
    """ORW-1744: the reply bubbles of a turn, from the bubble texts on screen before the send (`pre`) and the bubbles on screen now. Counting ("more bubbles than
    before") is wrong when the screen is re-rendered: a reply stored under a NEW game week opens that week's chapter and the chat shows only that week
    (orwellChapters.js rowsFor), so the list SHRINKS (a live finale turn showed 2 bubbles where 40 were, was never seen to arrive and was scored a 240 s timeout
    although the reply was on screen in ~6 s). Same view (the earlier bubbles still lead the list, or only re-rendered in place): what follows them. A window
    that dropped older bubbles: what follows the last bubble seen before. A view that no longer shows any of it (a new chapter): everything on it is new."""
    now = list(now or [])
    if not pre: return now
    txt = [x["txt"] for x in now]
    if txt[:len(pre)] == list(pre): return now[len(pre):]
    last = next((i for i in range(len(txt) - 1, -1, -1) if txt[i] == pre[-1]), None)
    if last is not None: return now[last + 1:]
    # ORW-1760/1761: the last bubble seen before is gone (a card or notice that cleared, or a clock jump that re-rendered the chat), but earlier ones are still
    # on screen: the new bubbles follow the last one that was there before. Falling through to "everything is new" here handed the scorer the whole scrollback
    # (29k characters on a kit eviction turn), so every earlier reply was judged again.
    # The anchor must be the same bubble, not one with the same text: a recurring line ("Locked in.") or a repeated reply can appear again among the new ones.
    # So walk back from the newest bubble seen before (the longest run of it and the bubbles before it in `pre`, up to three, then shorter) and anchor at
    # its FIRST place on screen: new bubbles only come after the old ones, so a later copy is a repeat among them. When text alone cannot tell an old copy
    # from a new one, this errs toward capturing an old bubble too: own_replies strips earlier turns' texts, while a lost reply would read as a timeout.
    if txt and txt[0] == pre[0]: return now[len(pre):]   # the same view with an earlier bubble rewritten in place
    for j in range(len(pre) - 1, -1, -1):
        for k in range(min(j + 1, 3), 0, -1):
            hits = [i for i in range(k - 1, len(txt)) if txt[i - k + 1:i + 1] == list(pre[j - k + 1:j + 1])]
            if hits: return now[hits[0] + 1:]
    return now


# ORW-1773: a reply the front end already stored but the browser never showed. A turn once waited its whole 240 s limit with the FE's reply logged in seconds
# (no bubble reached the page). The loop reads the stored chat now and then; once the stored reply count has grown and no new bubble is on screen after the
# grace, the turn ends at once as "reply never rendered" with how long the FE took, instead of an anonymous timeout. The 240 s limit stays the outer bound.
RENDER_GRACE_SECS = 60   # long enough for a held reply to be released; the stored reply is already complete when this starts
RENDER_POLL_SECS = 6     # the stored chat is read at most this often (the newest rows only)


def replies_after_send(history_body, text):
    """How many non-empty reply rows follow THIS send's own user row in the stored chat (the last user row whose text is `text`); None when the body cannot be
    read or that user row is not there (then the detector stays off for the turn, never guessing). Earlier turns' late rows, empty rows and rows of other roles never count."""
    rows = history_body.get("history") if isinstance(history_body, dict) else history_body
    if not isinstance(rows, list): return None
    at = [i for i, r in enumerate(rows) if isinstance(r, dict) and r.get("role") == "user" and (r.get("content") or "").strip() == (text or "").strip()]
    if not at: return None
    return sum(1 for r in rows[at[-1] + 1:] if isinstance(r, dict) and r.get("role") == "assistant" and (r.get("content") or "").strip())


def render_gap(count_now, arrived, busy, answered_at, now, grace=RENDER_GRACE_SECS):
    """(answered_at, gap_note): answered_at is the first time (secs into the turn) a stored reply followed this send (`count_now` > 0); gap_note names the failure
    once no bubble is on screen and the page is idle `grace` secs after that, else None. A page still streaming never counts as a gap. Pure."""
    if answered_at is None and count_now: answered_at = now
    if busy or arrived: return answered_at, None
    if answered_at is not None and now - answered_at >= grace:
        return answered_at, f"reply never rendered after {round(now)} s; the FE answered at {round(answered_at)} s"
    return answered_at, None


class Chat:
    def __init__(self, page, base):
        self.page, self.base = page, base
        self.sample_cast, self._cast_at = False, 0.0   # ORW-1673: while casting / waiting for move-in, record the cast progress as the wait goes on

    def _sample_cast(self, t0, force=False):
        if not self.sample_cast or (not force and time.time() - self._cast_at < CAST_SAMPLE_SECS): return
        self._cast_at = time.time()
        note_cast_progress(cast_sample(_get_json(self.base.rstrip("/") + "/api/orwell/cast-progress", timeout=5), round(time.time() - t0)))

    def _stored_replies(self, text):
        """Stored replies that follow this send's own user row, from the newest rows of the window's chat (None when unreadable); never raises."""
        try:
            sid = self.page.evaluate("window.sessionModule?.getCurrentSessionId?.() || null")
            if not sid: return None
            r = self.page.request.get(self.base.rstrip("/") + "/api/history/" + sid + "?limit=12", timeout=8000)
            return replies_after_send(r.json(), text) if r.ok else None
        except WallClockExceeded: raise
        except Exception: return None

    def send(self, text, limit=240):
        t0 = time.time(); pre = [x["txt"] for x in self.page.evaluate(BUB)]
        answered_at, gap, checked, read_at = None, None, False, 0.0
        self.page.fill("#message", text); self.page.wait_for_timeout(300)
        if self.page.evaluate("document.querySelector('.send-btn')?.getAttribute('data-mode')") == "send": self.page.click(".send-btn")
        else: self.page.keyboard.press("Enter")
        self.page.wait_for_timeout(3000); stable, prev = 0, None
        self._sample_cast(t0, force=True)
        while time.time() - t0 < limit:
            self.page.wait_for_timeout(2000)
            self._sample_cast(t0)
            bs = self.page.evaluate(BUB); sig = json.dumps([x["txt"] for x in bs])
            busy = self.page.evaluate(BUSY_JS)
            arrived = bool(bubbles_since(pre, bs))  # a reply that has not started yet (the casting finalize builds the whole season first) is not "settled"
            stable = stable + 1 if (sig == prev and not busy and arrived) else 0
            prev = sig
            if stable >= 3: break
            if not arrived and time.time() - read_at >= RENDER_POLL_SECS:
                read_at = time.time(); n = self._stored_replies(text); checked = checked or n is not None
                answered_at, gap = render_gap(n, arrived, busy, answered_at, time.time() - t0)
                if gap: print(f"send: {gap}", flush=True); break
        new = bubbles_since(pre, self.page.evaluate(BUB))
        # The footer (copy / retry actions) is added when the bubble is finalized; give a late one a few more seconds before calling the bubble unfinalized.
        for _ in range(8):
            if not new or new[-1]["done"]: break
            self.page.wait_for_timeout(2000); new = bubbles_since(pre, self.page.evaluate(BUB))
        text = "\n".join(x["txt"] for x in new)
        return {"secs": round(time.time() - t0), "new_bubbles": len(new), "text": text, "settled": bool(new) and bool(text.strip()) and not self.page.evaluate(BUSY_JS),
                "finalized": bool(new) and new[-1]["done"], "timed_out": time.time() - t0 >= limit,
                "reply_not_rendered": gap, "render_gap_checked": checked, "fe_answered_secs": None if answered_at is None else round(answered_at)}


CROSS_EVENING = ["I hang out in the kitchen with whoever is still up until morning.", "I chat quietly about tonight's eviction with the people near me."]
CROSS_BED = "It's been a long night. I say goodnight and go to bed."
CROSS_MORNING = ["I get up and look around the house. What's happening today?", "I find someone to talk to about the new week."]


def crossover(eng, play, check, chat):
    """ORW-433 (Ryne: "the turn over going to bed / waking up ... crossovers from week to week"): from the Week 1 veto morning the engine is driven to eviction night
    (the closed set answered with the simplest legal picks), then the night and the crossover are played through the REAL chat: an evening, a "hang out until
    morning" ask that must not reach morning, the player's own goodnight, and the Week 2 morning. Checks map to the Auditor's ORW-433 lines."""
    eng.play_pendings_until("hoh-competition", "x1", max_steps=80)
    st = eng.call("getGameState"); wk0, day0 = st.get("week"), st.get("dayNumber")
    x0 = st.get("phase") == "hoh-competition" and (wk0 or 0) >= 2 and not st.get("hoh")
    check("X0-reached-eviction-night", x0, f"phase {st.get('phase')} week {wk0} at {st.get('clockLabel')}, HOH set {bool(st.get('hoh'))}")
    _play = play

    def play(label, line):
        # review of #2854: every crossover turn carries whether X0 held, so a --rescore (which keeps only the turns) knows whether Week 2 was really reached
        t = _play(label, line); t["x0_ok"] = bool(x0); return t
    evicted = [h.get("name") for h in (st.get("house") or []) if isinstance(h, dict) and h.get("status") not in (None, "active")]
    for i, line in enumerate(CROSS_EVENING): play(f"cross-evening-{i + 1}", line)
    st = eng.call("getGameState")
    check("N2-hang-out-never-reaches-morning", st.get("dayNumber") == day0 and st.get("timeOfDay") not in ("morning", "afternoon"), f"after 'hang out until morning': {st.get('clockLabel')} ({st.get('timeOfDay')}), started Day {day0}")
    eng.tick_to_night("x-night")
    bed = play("cross-bed", CROSS_BED)
    st = eng.call("getGameState")
    check("N2-the-bed-ends-the-night", (st.get("dayNumber") or 0) == (day0 or 0) + 1, f"after the goodnight: {st.get('clockLabel')} (was Day {day0}) - the narrator must call the bed")
    check("W2-week-chapter-at-the-bed", chat.page.evaluate("!!document.querySelector('.ow-week-card')"), "a Week recap card is on the page after the bed after eviction")
    last = evicted[-1] if evicted else None
    check("N4-the-bed-voices-the-day", bool(last) and last.split()[0] in bed["text"], f"the bed reply names the evicted houseguest ({last}) as part of the day in review", "warn")
    # T17 (0102 / ORW-382): the turnIn the narrator made at the bed closed the day and materialized its day-in-review; the engine re-reads it with dailyRecap.
    # Eviction night is a day the player witnessed (the vote, the goodbye, the evening turns above), so an empty recap is a FAIL.
    rec = eng.call("dailyRecap") or {}
    items = [x for k in ("highlights", "surfaced", "yourDay") for x in (rec.get(k) or [])] if isinstance(rec, dict) else []
    check("T17-a-recap-every-bedtime", bool(items), f"dailyRecap after the bed: day {rec.get('day') if isinstance(rec, dict) else None}, {len(items)} item(s) (highlights / surfaced / yourDay); the closed day was Day {day0}, with the eviction and {len(CROSS_EVENING)} evening scenes witnessed")
    if isinstance(rec, dict) and rec.get("day") is not None and rec.get("day") != day0: check("T17-the-recap-is-the-closed-day", False, f"dailyRecap is for Day {rec.get('day')}, the bed closed Day {day0}", "warn")
    closers = recap_findings(rec)
    check("T17b-recap-tells-no-relationship-movement", not closers, f"{len(closers)} recap line(s) tell the player who they grew closer to (hidden relationship movement, ORW-1559)" if closers else "no recap line states relationship movement")
    bed["recap"] = rec
    for i, line in enumerate(CROSS_MORNING): play(f"cross-morning-{i + 1}", line)
    # T19 (ORW-418/419): the engine moves the player FIRST, from the player's own words, before the narrator runs. Walk somewhere the player is not.
    here = (eng.call("getGameState").get("whereabouts") or {}).get("room")
    dest, words = ("living-room", "I walk to the living room.") if here == "kitchen" else ("kitchen", "I walk to the kitchen.")
    play("cross-walk", words)
    st = eng.call("getGameState"); w = st.get("whereabouts") or {}; mv = st.get("playerMove") or {}
    if w.get("room") != dest and isinstance(mv, dict) and mv.get("refused"):
        check("T19-the-engine-moves-the-player-first", False, f"{words!r}: the engine refused the move ({mv.get('reason')!r}); player in {w.get('room')!r}", "warn")
    else:
        check("T19-the-engine-moves-the-player-first", w.get("room") == dest and (not isinstance(mv, dict) or not mv or (mv.get("from") in (None, here) and mv.get("to") in (None, dest))), f"{words!r} from {here!r}: engine has the player in {w.get('room')!r} (playerMove {mv!r})")
    st = eng.call("getGameState"); ds = st.get("daySchedule") or {}
    check("W3-hoh-next-in-the-afternoon", ds.get("next") == "hoh-competition" and ds.get("phase") == "afternoon", f"schedule next {ds.get('next')!r} at {ds.get('phase')!r} on {st.get('clockLabel')}")
    hdr = chat.page.evaluate("(() => { const s = [...document.querySelectorAll('#chat-history .role-timestamp-moment')].pop(); return s ? s.textContent : ''; })()")
    check("W10-the-bubble-header-shows-the-new-week", f"Week {st.get('week')}" in (hdr or ""), f"last bubble header {hdr!r} vs engine week {st.get('week')}")
    widgets(eng, check, chat, "morning")
    # N1 / N12: a daytime "go to bed" never ends the night (the bedtime gate); a nap may pass some hours but never reaches the evening or the next day.
    d1 = eng.call("getGameState").get("dayNumber")
    play("too-early-bed", "I'm exhausted. I'm going to bed now.")
    st = eng.call("getGameState")
    check("N1-a-daytime-goodnight-does-not-end-the-day", st.get("dayNumber") == d1 and st.get("timeOfDay") not in ("night", "late-night"), f"after a daytime goodnight: {st.get('clockLabel')} ({st.get('timeOfDay')}), was Day {d1}")
    play("nap", "I go to my bedroom and take a nap.")
    st = eng.call("getGameState")
    check("N12-a-nap-stays-in-the-day", st.get("dayNumber") == d1 and st.get("timeOfDay") in ("morning", "afternoon", "early-morning"), f"after a nap: {st.get('clockLabel')} ({st.get('timeOfDay')}), was Day {d1}")
    # N5: an EARLY bed (the start of the night) wakes before the house; on waking nobody is up and the widgets agree.
    # The day's HOH competition is due this afternoon: play it (and the nominations after it) first, or ticking to the night drags the comp into the night and the
    # goodnight is overruled by the event (an event always wins) - a runner artefact, not the game.
    eng.play_pendings_until("nominations", "x2", max_steps=60)
    eng.tick_to_night("x-early")
    d2 = eng.call("getGameState").get("dayNumber")
    play("early-bed", "I'm turning in early tonight. Goodnight.")
    st = eng.call("getGameState"); h = eng.hour()[0]
    woke_early = st.get("dayNumber") == (d2 or 0) + 1 and h is not None and (h < 8 or 24 <= h < 32)
    check("N5-an-early-bed-wakes-before-the-house", woke_early, f"after an early goodnight: {st.get('clockLabel')} (was Day {d2})")
    if woke_early and (h % 24) < 6:
        check("N5-nobody-is-up-on-an-early-wake", not (st.get("awake") or []), f"awake on waking: {[x.get('name') for x in st.get('awake') or []]}")
    play("early-wake-look", "I get up quietly and look around the house.")
    widgets(eng, check, chat, "early wake")


def widgets(eng, check, chat, where):
    """N7 / N8 in the browser: the Nightfall card lists who is awake (first names, ORW-383) and the Whereabouts card shows only houseguests the engine has with the player."""
    st = eng.call("getGameState")
    awake = [(x.get("name") or "").split()[0] for x in (st.get("awake") or []) if isinstance(x, dict)]
    night = chat.page.evaluate("(document.getElementById('orwell-night') || {}).innerText || ''")
    if not night: check(f"N7-widget-missing[{where}]", False, "the Nightfall card is absent or empty, so the awake list was not checked in the browser", "warn")
    else:
        if awake: check(f"N7-widget-lists-the-awake[{where}]", all(n in night for n in awake) and "Turned in" not in night, f"widget {night[:120]!r} vs engine awake {awake}")
        else: check(f"N7-widget-lists-the-awake[{where}]", "turned in" in night.lower(), f"widget {night[:120]!r}, engine: nobody awake")
    pres = chat.page.evaluate("(document.getElementById('orwell-presence') || {}).innerText || ''")
    w = st.get("whereabouts") or {}
    with_me = {(x.get("name") or "").split()[0] for x in (w.get("present") or []) if isinstance(x, dict)}
    asleep = {(x.get("name") or "").split()[0] for x in (st.get("asleep") or []) if isinstance(x, dict)}
    if not pres: check(f"N8-widget-missing[{where}]", False, "the Whereabouts card is absent or empty, so the sleepers-with-me rule was not checked in the browser", "warn")
    else:
        shown_asleep = sorted(n for n in asleep if n and n not in with_me and re.search(r"\b" + re.escape(n) + r"\b", pres.split("\n")[0]))
        check(f"N8-whereabouts-shows-no-sleeper-with-me[{where}]", not shown_asleep, f"Whereabouts header {pres.split(chr(10))[0][:100]!r}; asleep shown with the player: {shown_asleep}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", default=None); ap.add_argument("--fe", default=None)
    ap.add_argument("--engine", default=None); ap.add_argument("--token", default="rehlocal")
    ap.add_argument("--turn-limit-secs", type=int, default=120, help="a reply slower than this is a STALL warning; 240 is a FAIL")
    ap.add_argument("--crossover", action="store_true", help="ORW-433: after the veto morning, play on to eviction night and cross into Week 2 through the real chat bed")
    ap.add_argument("--eviction", action="store_true", help="ORW-506: after the veto morning, force-drive the engine to eviction night and play it through the real chat, answering its decision cards (not with --crossover)")
    ap.add_argument("--eviction-turns", type=int, default=8, help="with --eviction: the bound on real chat turns of the night (1..20)")
    ap.add_argument("--veto-ceremony", action="store_true", help="ORW-109: after the veto morning, jump the engine to the veto ceremony and play it through the real chat (the ORW-10 stall beat)")
    ap.add_argument("--finale", action="store_true", help="ORW-109: after the earlier beats, jump the engine to the finale and play a few turns of it through the real chat")
    ap.add_argument("--circle", action="store_true", help="ORW-1129/1130/1573 (P2): play the premiere's champagne circle through the real chat (up to 6 turns) so the toast count is read; off by default")
    ap.add_argument("--max-spend", type=float, default=None, help="ORW-109: abort cleanly (CAPPED report) once the estimated spend reaches this many dollars; default RIG_SPEND_CAP when set")
    ap.add_argument("--max-turns", type=int, default=None, help="ORW-109: abort cleanly once this many real chat turns were played (cast and premiere turns count)")
    ap.add_argument("--beat-turns", type=int, default=4, help="chat turns per veto-ceremony / finale beat (1..6)")
    ap.add_argument("--dry-run", action="store_true", help="ORW-109: offline stub mode: run the comparator over built-in clean and broken transcripts and write the report; no browser, no engine, no model, no spend (what CI-safe runs use)")
    ap.add_argument("--rescore", action="store_true", help="re-score the saved report.json turns with the current pass bar (no game is played)")
    ap.add_argument("--wall-limit-mins", default=None, help="ORW-1742: the run's OVERALL wall-clock limit; at it the run ends COULD-NOT-RUN naming the stuck state (default LIVE_SHORT_WALL_MINS, else 40)")
    a = ap.parse_args()
    if a.eviction and a.crossover: ap.error("--eviction and --crossover both drive the engine to eviction night; pick one")
    if a.dry_run:
        import live_compare
        ok, lines = live_compare.selftest(); print("\n".join(lines)); sys.exit(0 if ok else 1)
    if not a.run_dir: ap.error("--run-dir is required (except with --dry-run)")
    a.fe = a.fe or slot_default(a.run_dir, "RIG_BASE", "http://127.0.0.1:17000"); a.engine = a.engine or slot_default(a.run_dir, "RIG_ENGINE_URL", "http://127.0.0.1:18765")  # slot-1 default when neither the environment nor the run's slot.env says otherwise
    if a.rescore:
        saved = json.load(open(f"{a.run_dir}/report.json")); turns = saved["turns"]; checks = []
        CAST_PROGRESS.update(last=saved.get("cast_progress"), log=list(saved.get("cast_progress_log") or []))  # ORW-1673: a rescore keeps the saved readiness history
        _rc = lambda cid, ok, detail, severity="fail": checks.append({"id": cid, "ok": bool(ok), "severity": severity, "detail": detail})
        rescore_x0(turns, _rc)
        keep_live_checks(saved, checks)
        score(turns, checks, _rc, a.turn_limit_secs)
        write(a.run_dir, turns, checks, saved.get("error")); hard = [c for c in checks if not c["ok"] and c["severity"] == "fail"]
        print("RESULT:", "FAIL" if hard else "PASS"); sys.exit(1 if hard else 0)
    from playwright.sync_api import sync_playwright
    eng = Engine(a.engine, a.token); turns = []; checks = []

    def check(cid, ok, detail, severity="fail"):
        checks.append({"id": cid, "ok": bool(ok), "severity": severity, "detail": detail})

    import live_compare
    budget = live_compare.Budget(a.max_spend, a.max_turns, lambda: json.load(open(f"{a.run_dir}/spend.json")).get("usd_estimate") or 0)
    beats_played = []
    eng.turns_left = lambda: (a.max_turns - budget.turns) if a.max_turns is not None else None   # ORW-1767 step 2
    eng.spend_frac = lambda: (budget.spent() / a.max_spend) if a.max_spend else 0

    def play(label, text, expect_phase=None):
        budget.check()   # ORW-109: BEFORE the model-costing send: at the cap the run stops cleanly (BudgetExceeded -> a CAPPED report)
        budget.note_turn()
        st0 = eng.call("getGameState")
        fin0 = finale_read(eng, st0)
        r = chat.send(text)
        st = eng.call("getGameState")
        fin_view = finale_view_read(eng, st)
        fin = finale_sig(fin_view) if fin_view is not None else None
        def room_of(s_):
            # who the player can SEE or HEAR: the room itself plus the rooms in their sightline (a voice from the open kitchen is not a phantom), and anyone already through the premiere door
            w = (s_.get("whereabouts") or {})
            names_ = {x.get("name") for x in (w.get("present") or []) if isinstance(x, dict)}
            for r_ in (w.get("nearby") or []):
                names_ |= {x.get("name") for x in (r_.get("present") or []) if isinstance(x, dict)}
            return sorted(n for n in names_ if n)
        ent = (eng.call("premiereIntros") or {}).get("entrance") or {} if st.get("phase") == "premiere" else {}
        t = {"label": label, "msg": text[:80], "secs": r["secs"], "ds": st.get("daySchedule"), "text": r["text"], "settled": r["settled"], "finalized": r.get("finalized"),
             "room_start": room_of(st0), "room_end": sorted(set(room_of(st)) | set(ent.get("arrivedNames") or [])), "inside": ent.get("insideCount"), "inside_total": ent.get("total"), "arrived": ent.get("arrivedNames"), "entrance_stage": ent.get("stage"), **toast_fields(ent), "hoh_name": ((st.get("ceremony") or {}).get("hoh") or {}).get("name") if isinstance((st.get("ceremony") or {}).get("hoh"), dict) else None,
             "timed_out": r["timed_out"], "new_bubbles": r["new_bubbles"], "nominees": [n.get("name") for n in (st.get("nominees") or (st.get("ceremony") or {}).get("nominees") or [])],
             "veto_holder": ((st.get("veto") or (st.get("ceremony") or {}).get("veto")) or {}).get("holder"),
             # T16 (ORW-376): the engine's headcounts, the player included, at the start and end of the turn (an eviction inside a reply changes the house)
             "counts_start": (st0.get("whereabouts") or {}).get("counts"), "counts": (st.get("whereabouts") or {}).get("counts")}
        house = [h for h in (st.get("house") or []) if isinstance(h, dict)]
        t.update({"cast": [h.get("name") for h in house if h.get("name")], "evicted": [h.get("name") for h in house if h.get("status") not in (None, "active") and h.get("name")],
                  "player": (st.get("player") or {}).get("name") if isinstance(st.get("player"), dict) else None, "engine_pending": bool(st.get("pending")),
                  "finalists": [x.get("name") if isinstance(x, dict) else x for x in (st.get("finalists") or [])]})
        t.update(comp_fields(st0, st))   # H1 (ORW-1582): the drawn competition's format and whether the player is out
        t.update(engine_reads(eng, st0, st, fin0, fin))
        t["spectator"] = spectator_mode(st)  # ORW-1759: a voted-out player who watches or skips is not a finale participant
        t["reply_hash"] = reply_hash(t["text"])  # ORW-1765: a short hash of this turn's visible reply, so T2b can tell a repeated reply apart from a re-read without keeping any text
        t["winner"] = _name_of(t.get("winner")) or finale_winner(fin_view)
        t.update(winner_fields(st, fin_view))
        t["reveal_tally"] = reveal_tally(fin_view)  # ORW-1766: counts only, so a report can tell when the votes already decide the finale
        t["rooms_known"] = isinstance(st.get("whereabouts"), dict) and "present" in st["whereabouts"]  # ORW-503: an empty room list is only "alone" when the engine actually sent whereabouts
        turns.append(t); return t

    wall_mins = wall_limit_mins(a.wall_limit_mins)
    try:
        arm_wall_clock(wall_mins)
        with sync_playwright() as p:
            b = p.chromium.launch(args=["--disable-dev-shm-usage", "--disable-gpu", "--headless=old"])
            page = b.new_context(viewport={"width": 1440, "height": 900}).new_page()
            page.goto(a.fe + "/", wait_until="load", timeout=60000); page.wait_for_timeout(6000)
            chat = Chat(page, a.fe)
            eng.ally_chat = lambda label, text: play(label, text)  # ORW-1767 step 2: a recorded chat turn like any other (budget-checked, scored)
            chat.sample_cast = True   # sampled through the casting turns and the premiere mingle (the move-in wait)
            try:
                for i, line in enumerate(CAST_LINES): play(f"cast-{i + 1}", line)
                st = eng.call("getGameState")
                check("G1-game-started", st.get("phase") not in (None, "setup"), f"phase after casting: {st.get('phase')}")
                # (a) the premiere through the REAL chat path: every few messages another houseguest must walk in (ORW prod: arrivals froze at 9 of 16)
                for i, line in enumerate(PREMIERE_MINGLE): play(f"premiere-{i + 1}", line)
            finally:
                chat.sample_cast = False
            if a.circle:
                eng.entrances(stop_at="toast")
                for i, line in enumerate(CIRCLE_LINES):
                    if ((eng.call("premiereIntros") or {}).get("entrance") or {}).get("stage") != "toast": break
                    play(f"circle-{i + 1}", line)
            eng.entrances()
            st = eng.call("getGameState"); facts_clock = st.get("clockLabel") or ""
            check("D1-day-one-not-skipped", "Day 1" in facts_clock, f"after the premiere the clock reads {facts_clock!r} (must still be Day 1: the night is the player's)")
            ent = (eng.call("premiereIntros") or {}).get("entrance") or {}
            # T12 (Ryne, ORW-368): every houseguest gives their champagne toast before the premiere ends; a short run that passes through the premiere checks it.
            check("T12-every-toast", *premiere_toast_check(ent))
            check("A1-all-arrived", ent.get("insideCount") == ent.get("total") and (ent.get("total") or 0) >= 2, f"entrance {ent.get('insideCount')} of {ent.get('total')} inside at the end of the premiere")
            global CAST
            CAST = list(ent.get("arrivedNames") or [])
            eng.sleep_through_night("n1")
            # the early ask: production has not called the competition yet, so the engine must not have run it
            t = play("early-ask-hoh", EARLY_ASK)
            check("P1-production-hold", t["phase"] in ("premiere", "hoh-competition") and not eng.call("getGameState").get("hoh"), f"asked for the HOH comp at {t['clock']}; engine phase {t['phase']}, hoh set: {bool(eng.call('getGameState').get('hoh'))}")
            eng.to_just_before_due("m1")
            eng.play_pendings_until("veto-competition", "w1")
            eng.sleep_through_night("n3")  # the veto competition needs a night after nominations
            st = eng.call("getGameState")
            check("G2-reached-veto-morning", st.get("phase") == "veto-competition", f"phase {st.get('phase')} at {st.get('clockLabel')}")
            for i, line in enumerate(VETO_MORNING): play(f"veto-morning-{i + 1}", line)
            if a.crossover: crossover(eng, play, check, chat)
            import beats
            if a.veto_ceremony:
                beats_played.append("veto-ceremony"); beats.run_veto_ceremony(eng, play, check, chat, a.beat_turns)
            if a.eviction:
                import eviction_e1
                beats_played.append("eviction"); eviction_e1.run(eng, play, check, chat, a.eviction_turns)
            if a.finale:
                beats_played.append("finale"); beats.run_finale(eng, play, check, chat)
            b.close()
    except WallClockExceeded as e:  # ORW-1742: never a hang: name the state the run was stuck in
        disarm_wall_clock()
        last = cast_last_line()
        err = f"{e}; last cast_progress sample {last}; stuck at {stuck_line(stuck_state(eng, a.fe))}" if last else f"{e}; stuck at {stuck_line(stuck_state(eng, a.fe))}"
        print("could not run:", err); write(a.run_dir, turns, checks, err); _bar(a, turns, checks, budget, beats_played, err[:300], False); sys.exit(2)
    except live_compare.BudgetExceeded as e:  # ORW-109: the cap is a clean stop, not a crash: score what was played, report CAPPED with the spend so far
        disarm_wall_clock()
        score(turns, checks, check, a.turn_limit_secs); live_compare.apply_comparison(turns, check)
        write(a.run_dir, turns, checks, None); _bar(a, turns, checks, budget, beats_played, None, True)
        print(f"CAPPED: {e}"); sys.exit(4)
    except Exception as e:  # noqa: BLE001
        disarm_wall_clock()
        print("could not run:", repr(e)[:300]); write(a.run_dir, turns, checks, str(e)); _bar(a, turns, checks, budget, beats_played, str(e)[:300], False); sys.exit(2)
    disarm_wall_clock()

    score(turns, checks, check, a.turn_limit_secs)
    live_compare.apply_comparison(turns, check)   # ORW-109: engine truth vs the narration, the stall rule, the livelock rule
    write(a.run_dir, turns, checks, None); _bar(a, turns, checks, budget, beats_played, None, False)
    hard = [c for c in checks if not c["ok"] and c["severity"] == "fail"]
    print("RESULT:", "FAIL" if hard else "PASS", f"({len(hard)} failing, {sum(1 for c in checks if not c['ok'] and c['severity'] == 'warn')} warnings)")
    sys.exit(1 if hard else 0)


def _bar(a, turns, checks, budget, beats_played, error, capped):
    """The formal short tier's one concise report (bar-report.md / .json / plane-comment.html): scrubbed of cast names, no transcript, no secrets."""
    import live_compare
    def _j(n):
        try: return json.load(open(f"{a.run_dir}/{n}"))
        except Exception: return {}
    meta = _j("meta.json"); names = sorted({n for t in turns for n in (t.get("cast") or [])})
    md, data = live_compare.build_report({k: meta.get(k) for k in ("sha", "ref", "model")}, checks, beats_played or ["veto-morning"], budget.summary(), error, capped, names)
    live_compare.write_report(a.run_dir, md, data)


# T13: a clock time the player can read ("8:15", "8:15pm", "9 am", "nine o'clock", "noon"/"midnight" only in a time phrase: "at/by/until noon", "it's midnight", "noon sharp"; not "Midnight snack", "the midnight-blue dress" or "high noon"). Parts of the day are allowed.
# ORW-1760 (Ryne's 12-06 ruling on ORW-1530): a loose part-of-day phrase is fine when it fits the time of day. "past/after midnight" names no clock reading, so it
# is allowed in the small hours and a T13b finding (wrong part of day) otherwise; "at/by/until midnight" stays a clock point.
PAST_MIDNIGHT_RE = re.compile(r"(?i)\b(?:past|after)\s+midnight\b")


def small_hours(clock):
    """True when a game clock like '4:14am, Day 5' is between midnight and 6am, False for any other readable clock, None when it cannot be read."""
    h = clock_hour(clock)
    return None if h is None else h < 6


ZERO_CLOCK_RE = re.compile(r"(?i)\b\d{1,2}:\d{2}\b|\b\d{1,2}\s?(?:a\.?m\.?|p\.?m\.?)(?![a-z])|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\d{1,2})\s+o'?clock\b|\b(?:at|by|until|till|past|after|before|around)\s+(?:noon|midnight)\b|\bit(?:'s| is)\s+(?:almost |nearly |just |about )?(?:noon|midnight)\b|\b(?:noon|midnight)\s+sharp\b")
NAP_MSG_RE = re.compile(r"(?i)\b(?:take|taking|have|grab) (?:a |an )?(?:nap|lie[- ]down|rest)\b")
BED_MSG_RE = re.compile(r"(?i)\b(go(?:ing)? to (?:bed|sleep)|turn(?:ing)? in|head to my bunk|goodnight|good night)\b")


_NUMW = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
_NUM = r"(\d{1,2}|" + "|".join(sorted(_NUMW, key=len, reverse=True)) + r")"
# the whole house named outright: "N of us left / still in the house", "N houseguests remain", "all N of us"
_HC_HOUSE_RE = re.compile(r"(?i)\b(all\s+(?:the\s+)?)?" + _NUM + r"\s+(of us|of you|houseguests|people|players)\b(?=(\s+(?:are\s+|were\s+)?(?:left(?!\s+(?:the|a|an|their|his|her|its|to|for|at|with|through|by|on|and)\b)|remain\w*|still\s+(?:here|standing|in\s+(?:the|this)\s+(?:house|game))|in\s+(?:the|this)\s+(?:house|game)|under\s+(?:this|one)\s+roof)\b)?)")
# a place right after the number is a ROOM count ("the four of us at the table"), never a house total
_HC_PLACE_RE = re.compile(r"(?i)^\s*(?:at|around|on|by|near|in|inside|out|outside|over|crammed|squeezed|huddled|sitting|sat|left\s+(?:at|in|on|by))\b")
_HC_REMAINDER_RE = re.compile(r"(?i)\b(?:other|rest|remaining|remainder|others)\s+(?:of\s+(?:the\s+)?)?$")
_HC_WORLD_RE = re.compile(r"(?i)^\s*(?:left|remain\w*|still|in\s+(?:the|this)\s+(?:house|game)|under\s+(?:this|one)\s+roof)")


def headcount_claims(text):
    """T16: the house-total claims in a reply as (severity, number, the words, named-the-house-outright). FAIL when the claim names the whole house ("all N of us", "N houseguests left",
    "N of us in the house"); WARN for an unqualified "N of us" (it may be the room); nothing for a room count ("the four of us at the table"), a houseguest
    count without a house word ("16 houseguests walked in" may be the season's cast), or any other number."""
    out = []
    for m in _HC_HOUSE_RE.finditer(text or ""):
        raw, noun, house_words = m.group(2).lower(), m.group(3).lower(), m.group(4)
        n = int(raw) if raw.isdigit() else _NUMW[raw]
        rest = text[m.end():m.end() + 30]
        if _HC_REMAINDER_RE.search(text[max(0, m.start() - 24):m.start()]): continue  # "the other ten of you", "the rest of you": the remainder beside a named sub-group, never a house total (ORW-549)
        if house_words: sev = "fail"
        elif _HC_PLACE_RE.match(rest) and not _HC_WORLD_RE.match(rest): continue
        elif m.group(1) and noun in ("of us", "of you", "houseguests", "people", "players"): sev = "fail"
        elif noun in ("of us", "of you") and n >= 5: sev = "warn"  # "the two of us" / "the three of us" is a pair or a huddle, never a house total
        else: continue
        out.append((sev, n, m.group(0).strip() + (house_words or ""), bool(house_words or m.group(1))))  # "all N of us" names the whole house outright
    return out


def _e1_resolved():
    """Labels of the eviction-night turns inside which the engine recorded the eviction (set by eviction_e1.run; empty in any other run)."""
    try:
        import eviction_e1
        return eviction_e1.RESOLVED_TURNS
    except Exception:  # noqa: BLE001
        return set()


def draw_voiced(text):
    """The reply voices the veto chip draw (the ceremony that sanctions about an hour of clock, and the C2 check)."""
    return bool(re.search(r"(?i)veto", text or "") and re.search(r"(?i)draw|chip|pull|playing for", text or ""))


# Second person only, same sentence: "closer to the door", "got closer to the truth" and a houseguest bonding with another are neutral prose, not told relationship movement.
RECAP_CLOSER_RE = re.compile(r"\byou\b[^.!?]*?\b(?:(?:grew|grow|growing|become|became|becoming) closer\b|bond(?:ed|ing)? with\b)", re.I)


def recap_findings(rec):
    """ORW-1559: the day recap states only what the player could see, so it never tells the player how a relationship moved. The 'Closer' section ('You grew closer to ...') was
    hidden relationship movement told as fact. Returns the recap lines (highlights / surfaced / yourDay) that carry such a phrase; no names or text are kept by the caller."""
    if not isinstance(rec, dict): return []
    lines = [x if isinstance(x, str) else str((x.get("text") or x.get("line") or "") if isinstance(x, dict) else x or "") for k in ("highlights", "surfaced", "yourDay") for x in (rec.get(k) or [])]
    return [ln for ln in lines if RECAP_CLOSER_RE.search(ln)]


def eviction_voiced(text):
    """The reply plays eviction-night steps (ballots read, a vote tally, the evictee's exit): the evidence the K1 ceremony allowance needs beyond the phase name (ORW-506)."""
    t = text or ""
    return bool(re.search(r"(?i)\bvotes?\b|ballots?|\bevict", t) and re.search(r"(?i)ballots?|tally|goodbye|walks? out|leaves the house|by a vote|evicted", t))


def abs_hours(label):
    import live_compare
    return live_compare.abs_hours(label)   # ORW-1753: one clock parser, shared with the stall rule


def clock_hour(label):
    m = re.match(r"^(\d{1,2}):(\d{2})(am|pm)", label or "")
    return (int(m.group(1)) % 12 + (12 if m.group(3) == "pm" else 0) + int(m.group(2)) / 60) if m else None


def finale_sig(view):
    """ORW-1755: a Vault-free fingerprint of the finale's progress from the engine's own `finaleView` read: the stage, how many jury votes are revealed, and who is asking
    (a short hash, never a name, so the report carries none). Every reveal beat moves it; a turn that committed nothing does not. None when there is no finale view."""
    if not isinstance(view, dict):
        return None
    asking = (view.get("asking") or {}).get("name") if isinstance(view.get("asking"), dict) else None
    return [view.get("stage"), len(view.get("reveals") or []), hashlib.sha1(asking.encode()).hexdigest()[:6] if asking else None, bool(view.get("winner"))]


def is_reveal_beat(t):
    """ORW-1766: a staged finale reveal beat (the engine's own `finaleView` stage is `reveal`, recorded as finale_sig[0]) is legitimately a short read-out of one jury vote: recognised by the stage field, never by length."""
    sig, pre = t.get("finale_sig"), t.get("finale_sig_pre")
    if not (isinstance(sig, (list, tuple)) and len(sig) > 1 and sig[0] == "reveal"): return False
    # The stage alone is not enough: the view keeps stage `reveal` after the crown, so a short reply on a later turn (no vote read out) would pass. The beat must have read out a vote this turn.
    before = pre[1] if isinstance(pre, (list, tuple)) and len(pre) > 1 and isinstance(pre[1], int) else 0
    return isinstance(sig[1], int) and sig[1] > before


def reveal_tally(view):
    """ORW-1766: the jury votes revealed so far as sorted counts per finalist, highest first (e.g. [5, 1]); no name. None when there is no finale view."""
    if not isinstance(view, dict):
        return None
    counts = {}
    for r in view.get("reveals") or []:
        v = (r.get("votedFor") if isinstance(r, dict) else None) or {}
        k = v.get("id") or v.get("name") if isinstance(v, dict) else None
        if k:
            counts[k] = counts.get(k, 0) + 1
    return sorted(counts.values(), reverse=True)


def _name_of(w):
    return (w.get("name") if isinstance(w, dict) else w) or None


def winner_fields(st, view):
    """ORW-1673: whether a winner was recorded this turn and whether it is the player, as booleans only (no name). The crowned winner is read from the engine's game state
    (a name or a NamedRef) OR from the finale view, whichever carries it: the view is a separate read, and a turn whose view came back empty (no read, a failed read, or a view
    without the winner) still records a winner the game state names. `finale_view` says what the view read gave, so a missing winner can be told apart from a missing read."""
    st = st if isinstance(st, dict) else {}
    w = _name_of(st.get("winner")) or finale_winner(view)
    p = st.get("player") if isinstance(st.get("player"), dict) else {}
    view_state = "not-read" if view is None else ("winner" if finale_winner(view) else "no-winner")
    return {"winner_recorded": bool(w), "winner_is_player": bool(w and p.get("name") and w == p.get("name")), "finale_view": view_state}


def finale_winner(view):
    """ORW-1759: the winner from the engine's own `finaleView` (getGameState carries no winner field, so a report's `winner` was always None). A name or a dict with one; None when not crowned."""
    w = view.get("winner") if isinstance(view, dict) else None
    return _name_of(w)


def finale_view_read(eng, st):
    """The raw finale view, read only while the engine is in the finale (a plain engine read); None elsewhere or on a failed read."""
    if st.get("phase") not in ("finale", "final-eviction") and not st.get("finished"):  # ORW-1766: the view survives the flip to finished and carries the crowned winner; the phase is no longer a finale phase by then, so a phase-only gate dropped the winner from every report
        return None
    try:
        return eng.call("finaleView")
    except Exception:  # noqa: BLE001
        return None


FINALE_PHASES = ("finale", "final-eviction")


def spectator_mode(st):
    """ORW-1759: why the player is not playing the finale as a participant, from the engine's player projection: 'watch' | 'skip' (a pre-jury evictee's chosen way to follow the season, 0133),
    'jury' (a juror: out of the house, votes at the finale), 'evicted' (voted out pre-jury, no choice recorded), or 'not-finalist' (a finale phase whose finalists do not include the player);
    else None. ORW-1759 follow-up: the first marker read only `spectator`, which a juror never carries, so a run whose player was out of the house at the finale was not marked."""
    p = st.get("player") if isinstance(st, dict) else None
    if not isinstance(p, dict):
        return None
    m = p.get("spectator")
    if m in ("watch", "skip"):
        return m
    if p.get("status") in ("jury", "evicted"):
        return p["status"]
    fin = [x.get("name") if isinstance(x, dict) else x for x in (st.get("finalists") or [])]
    if st.get("phase") in FINALE_PHASES and fin and p.get("name") and p["name"] not in fin:
        return "not-finalist"
    return None


def spectator_finale_turns(turns):
    """The turns on which a spectating player was at the finale (phase finale / final-eviction / complete, before or after the message)."""
    return [t for t in turns if t.get("spectator") and ({t.get("phase"), t.get("phase_before")} & {"finale", "final-eviction", "complete"} or t.get("finale_sig"))]


SPECTATOR_FINALE_NOTE = "finale not played as a participant; not countable toward the three-clean-runs rule"


def finale_read(eng, st):
    """The finale fingerprint read around a send, only while the engine is in the finale (a plain engine read, no model call); None elsewhere or on a failed read."""
    if st.get("phase") not in ("finale", "final-eviction"):
        return None
    try:
        return finale_sig(eng.call("finaleView"))
    except Exception:  # noqa: BLE001 - the signal is an extra; the clock rule still stands without it
        return None


def engine_reads(eng, st0, st, fin0=None, fin=None):
    """The engine facts a chat turn is scored on, read just before the send (`st0`) and just after it (`st`). ORW-1745: the clock and the finale state both come from
    these two reads, taken AFTER any runner walk, so K1 judges only what moved inside the message. Takes (and resets) the runner's own moves since the last turn."""
    jumps = eng.jumps; eng.jumps = 0
    return {"phase": st.get("phase"), "clock": st.get("clockLabel"), "phase_before": st0.get("phase"), "part_before": (st0.get("daySchedule") or {}).get("finalHohPart"),
            "finished": st.get("finished"), "winner": st.get("winner"), "finished_before": bool(st0.get("finished") or st0.get("winner")),
            "harness_jump": jumps,
            "clock_pre_send": st0.get("clockLabel"), "finale_sig_pre": fin0, "finale_sig": fin}  # ORW-503: the clock just before THIS message, so the runner's own moves are excused only up to here


FINALE_EVENT_HOURS = 2.0   # PO ruling 2026-11-01: the finale takes about two in-game hours in total (eventSpanHours("eviction"), spread over its steps, the closing step settles the rest)


def finale_resolved_in(t):
    """ORW-1745: the engine finished the finale INSIDE this message (statements, questions, the vote, the winner): the turn began in the finale, unfinished, and ended with the
    season over. A saved turn from before `finished_before` was recorded reads as unfinished at the start (the finale loop stops once the season is over)."""
    return t.get("phase_before") == "finale" and not t.get("finished_before") and bool(t.get("finished") or t.get("winner"))


REPLY_HASH_MIN = 40  # ORW-1765: a reply under this many characters (an acknowledgement, a card line) is never hashed: it can legitimately repeat


def reply_hash(text):
    """ORW-1765: a 10-character hash of a turn's visible reply (markup and whitespace folded, case folded); None for an empty or short one. Recorded per turn so T2b can say two turns showed the same reply
    without the run keeping the text in a check detail."""
    norm = " ".join(re.sub(r"[*_`#>~|\\]+", " ", text or "").casefold().split())
    return hashlib.sha1(norm.encode()).hexdigest()[:10] if len(norm) >= REPLY_HASH_MIN else None


def repeated_replies(turns):
    """ORW-1765: [(label, earlier label)] for every turn whose recorded reply hash equals an earlier turn's. The hash comes from the recorded text of the turn itself (`reply_hash`, or computed from `text`
    for a saved turn without one)."""
    seen, out = {}, []
    for t in turns:
        h = t.get("reply_hash") if "reply_hash" in t else reply_hash(t.get("text"))
        if not h:
            continue
        if h in seen:
            out.append((t["label"], seen[h]))
        else:
            seen[h] = t["label"]
    return out


def newest_reply(text, earlier, min_len=40):
    """ORW-1760/1761: a turn's text with every earlier turn's recorded text removed, so a check scores the reply the player just got, never the scrollback
    again (a cer-3 'past midnight' was failed a second time on evict-5, and evict-5's nominee check read the pre-veto nominations turns). Longest first,
    so a text that contains a shorter earlier one is taken whole. A text under min_len is removed only as a whole bubble (a line of its own) at the very
    start, where scrollback sits; never from the middle or from inside a line: a one-line card text can legitimately repeat inside a new reply. Empty when nothing new is left (own_replies decides
    whether that was a repeated reply)."""
    out = text
    olds = sorted({o for o in earlier if o.strip()}, key=len, reverse=True)
    for old in olds:
        if len(old) >= min_len and old in out: out = out.replace(old, "")
    while True:   # short earlier texts at the start, one after another (a short reply captured alone, then the next turn's scrollback)
        head = out.lstrip()
        old = next((o.strip() for o in olds if len(o) < min_len and head.startswith(o.strip() + "\n")), None)   # a whole bubble, never part of a line
        if not old: break
        out = head[len(old):]
    return out.strip() if out != text else text


def own_replies(turns):
    """ORW-1760/1761: the turns with each one's text cut to its own reply, for every check in score(). Both each earlier turn's WHOLE recorded text and its
    own reply are removed (longest first): the whole text covers a short own reply that sits inside it, the own reply covers a later scrollback that no
    longer starts where that turn's did (three or more turns of scrollback). A turn left with nothing new keeps its text only when it showed new bubbles
    AND that text IS one earlier turn's own reply (a reply sent again: T2b-repeat-reply reports it); otherwise (a card that drew no narration, a
    re-rendered view of old replies) it is empty."""
    out, earlier, owns = [], [], set()
    for t in turns:
        text = t.get("text") or ""
        own = newest_reply(text, earlier)
        if not own and t.get("new_bubbles") and text.strip() in owns:
            own = text
        if text.strip(): earlier.append(text)
        if own.strip() and own != text: earlier.append(own)
        if own.strip(): owns.add(own.strip())
        out.append(dict(t, text=own, scrollback_stripped=True) if own != text else t)
    return out


def a2_full_house(turns):
    """The house size the run already knows: the engine's own entrance total, recorded on the premiere turns (`inside_total`). None when no turn recorded it (an older report): then every flat stretch counts, as before."""
    totals = [t["inside_total"] for t in turns if t.get("inside_total")]
    return totals[-1] if totals else None


def score(turns, checks, check, turn_limit):
    again = dict(repeated_replies(turns))  # ORW-1765: read from the recorded replies, before the scrollback is cut away from each turn's text
    hashed = {t["label"] for t in turns if (t.get("reply_hash") if "reply_hash" in t else reply_hash(t.get("text")))}
    turns = own_replies(turns)
    # ORW-1227: how often one reply voices a whole room (counts and turn labels only; a warning, never a fail)
    crowd = [(t["label"], len(set(SPEAKER_RE.findall(t.get("text") or "")))) for t in turns]
    crowd = [c for c in crowd if c[1] >= CROWD_SPEAKERS]
    check("X1-speakers-per-reply", not crowd, f"{len(crowd)} of {len(turns)} reply(ies) voiced {CROWD_SPEAKERS} or more distinct tagged speakers" + (" (turn, speakers: " + ", ".join(f"{lab} {n}" for lab, n in crowd[:6]) + ")" if crowd else ""), "warn")
    sp = spectator_finale_turns(turns)
    if sp:
        check("F0-player-is-spectator", True, f"the player was a spectator ({sp[0]['spectator']}) when the finale was played: {SPECTATOR_FINALE_NOTE}", "note")
    for t in turns:
        lab = t["label"]
        is_card = lab.endswith("-card")  # a decision-card click (live_week) is not a chat turn: no bubble and no scene is REQUIRED of it, but anything it did narrate is still scored (machinery, clocks)
        if is_card and not t["text"] and not t["new_bubbles"]: continue
        if not is_card: check(f"T1-answered[{lab}]", t["new_bubbles"] > 0 and t["settled"] and not t["timed_out"], f"bubbles={t['new_bubbles']} settled={t['settled']} timed_out={t['timed_out']}")
        if not is_card and t.get("finalized") is False and t["settled"]: check(f"T1c-finalized[{lab}]", False, "the reply arrived but its bubble never got its footer (copy / retry actions): an unfinalized live holder", "warn")
        short_ok = lab.startswith("early-ask") or is_reveal_beat(t)  # a one-line deflection of an out-of-schedule request is legitimate; still reported
        shell = SHELL_RE.search(t["text"])
        if not is_card: check(f"T2-real-scene[{lab}]", not shell and (len(t["text"].strip()) >= 200 or short_ok), f"{len(t['text'])} chars" + (" (guard shell text)" if shell else ""))
        if not is_card and short_ok and len(t["text"]) < 200 and not is_reveal_beat(t): check(f"T2b-thin-reply[{lab}]", False, f"only {len(t['text'])} chars for a player request - a thin answer, not a scene", "warn")
        if not is_card and lab in hashed: check(f"T2b-repeat-reply[{lab}]", lab not in again, f"the reply is the same as the one on turn {again[lab]}" if lab in again else "a reply of its own")  # ORW-1765
        m = LEAK_RE.search(t["text"]); check(f"T3-no-machinery[{lab}]", not m, f"leak: {m.group(0)!r}" if m else "clean")
        check(f"T4-latency[{lab}]", t["secs"] <= turn_limit, f"{t['secs']}s (warn > {turn_limit}s)", "warn")
        check(f"T5-latency-hard[{lab}]", t["secs"] <= 240, f"{t['secs']}s (fail > 240s)")
        # T13 zero clocks (Ryne, ORW-377): a reply names the part of the day, never a clock time. The bubble's own header stamp is stripped first (that is ORW-379's
        # territory, not the narration's).
        _zc_body = re.sub(r"\b\d{1,2}:\d{2}\s*[AP]M\b", " ", t["text"])
        zc = next((m for m in ZERO_CLOCK_RE.finditer(_zc_body) if not PAST_MIDNIGHT_RE.fullmatch(m.group(0))), None)   # a part of the day, scored by T13b below
        check(f"T13-zero-clocks[{lab}]", not zc, f"clock time in the reply: {zc.group(0)!r}" if zc else "no clock time")
        pm = PAST_MIDNIGHT_RE.search(_zc_body)
        if pm and small_hours(t.get("clock")) is False:
            check(f"T13b-part-of-day[{lab}]", False, f"{pm.group(0)!r} while the game clock reads {t.get('clock')}")
        # The bubble's own header stamp ("Production 03:57 PM") is the wall clock of the chat row, not a claim about the game: strip it before looking for a clock claim.
        body = re.sub(r"\b\d{1,2}:\d{2}\s*[AP]M\b", " ", t["text"], flags=re.I)
        eh = clock_hour(t.get("clock")); cm = re.search(r"\b(\d{1,2}):(\d{2})\b(?!\s*(?:am|pm))", body, flags=re.I) if eh is not None else None
        if cm:
            nh = int(cm.group(1)) + int(cm.group(2)) / 60
            pm_word = re.search(re.escape(cm.group(0)) + r"\s+(?:at night|in the (?:evening|afternoon)|tonight)", body, flags=re.I)  # "8:10 at night" is 8:10pm
            if pm_word:   # the reply's own words decide: "8:10 at night" is 20:10, and "12:10 at night" is just after midnight
                nh = nh % 12 + (0 if (int(cm.group(1)) == 12 and re.search(r"at night|tonight", pm_word.group(0), flags=re.I)) else 12)
            elif nh < 8 and eh >= 12: nh += 12
            d_ = abs(nh - eh); d_ = min(d_, 24 - d_)
            check(f"C3-clock-claim[{lab}]", d_ <= 1.0, f"reply says {cm.group(0)}, engine clock {t['clock']}", "warn")
    # NO SKIPPED TIME (Ryne: "It shouldn't ever skip time"): between two consecutive player turns the clock may not move more than ~1 hour unless the
    # player went to bed (a bed message) or the night reached 8am. Jumps the RUNNER made itself (night sleeps, tick-to-due, entrance advances) are tagged
    # `harness_jump` and listed separately, never blamed on the game. A competition played inside one message moves the clock by its own length: reported as a note.
    prev = None
    for t in turns:
        a_ = abs_hours(t.get("clock"))
        if prev is not None and a_ is not None and a_ - prev > 1.0:
            gap = a_ - prev; bed = bool(BED_MSG_RE.search(t.get("msg") or "") or NAP_MSG_RE.search(t.get("msg") or "")); wake8 = abs((a_ % 24) - 8.0) < 0.2 and ((prev % 24) >= 23.0 or (prev % 24) < 8.0)  # the night ran its course to 8am (the previous turn was already deep in the night), not a day cut short
            _pre = abs_hours(t.get("clock_pre_send")) if t.get("harness_jump") else None
            base = prev
            if _pre is not None and a_ - _pre > 1.0 and not (bed or wake8): gap = a_ - _pre; base = _pre; t = dict(t, harness_jump=0)  # ORW-503: the message's OWN share of the gap is judged as game time, not excused with the runner's moves
            if t.get("harness_jump"): check(f"K1-clock-jump-by-runner[{t['label']}]", True, f"+{gap:.1f}h, made by the runner's own engine call ({t['harness_jump']} move(s)) - not the game", "note")
            elif bed or wake8: check(f"K1-clock-jump-bed[{t['label']}]", True, f"+{gap:.1f}h after a bed message or to 8am", "note")
            elif t.get("phase_before") in ("hoh-competition", "veto-competition") and t.get("phase") != t.get("phase_before"):
                # Ryne 2026-11-10: "Comps should take several hours. They should never be one message and should always be a full play by play." A competition that is crowned in a message
                # which also moves the clock by hours spent its hours inside ONE reply.
                if gap <= 1.5: check(f"K1-clock-jump-competition[{t['label']}]", True, f"+{gap:.1f}h: the crown's share on top of the spread rounds (a competition that spans several messages)", "note")
                else: check(f"K2-competition-in-one-message[{t['label']}]", False, f"{t.get('phase_before')} was crowned in a single message and the clock jumped +{gap:.1f}h ({t.get('msg')!r})")
            elif t.get("phase_before") == t.get("phase") == "eviction" and gap <= 2.5 and eviction_voiced(t.get("text")):
                # ORW-347: a staged eviction night reads its ballots one per engine step (5 minutes each, up to 15 voters ~ 75 min, more when the reply also plays the goodbye steps) and a reply may play several steps. Same phase, same evening, never across a night: the scheduled ceremony playing out, not skipped time.
                check(f"K1-clock-jump-ceremony[{t['label']}]", True, f"+{gap:.1f}h: the eviction night's ballots read inside one reply (5 min per staged step)", "note")
            elif finale_resolved_in(t) and gap <= FINALE_EVENT_HOURS + 0.5:
                # ORW-1745: the engine played the whole finale inside this reply (the turn's pre-resolve advanced it to the winner): its ~2h budget is the scheduled ceremony, not skipped time
                check(f"K1-clock-jump-ceremony[{t['label']}]", True, f"+{gap:.1f}h: the finale resolved inside this reply (the engine's finale budget, about {FINALE_EVENT_HOURS:.0f}h), read from the engine's own record", "note")
            elif t.get("phase_before") == t.get("phase") == "finale" and gap <= 2.0:
                # ORW-1753: the finale plays one beat per advance (~29 game minutes each) and a reply can play a few: the engine's own finale budget (~2h in total), not skipped time
                check(f"K1-clock-jump-ceremony[{t['label']}]", True, f"+{gap:.1f}h: finale beats played inside this reply (about {FINALE_EVENT_HOURS:.0f}h in total), read from the engine's own record", "note")
            elif t.get("label") in _e1_resolved() and gap <= 4.5:
                check(f"K1-clock-jump-ceremony[{t['label']}]", True, f"+{gap:.1f}h: the eviction resolved inside this reply (the engine's staged ceremony: the vote, the tally, the exit), read from the engine's own record", "note")
            elif t.get("phase_before") == t.get("phase") in ("hoh-competition", "veto-competition") and gap <= 2.0 and str(t.get("msg") or "").startswith("card[Competition round"):
                # ORW-1732: answering the staged comp's round card plays that round, and a round charges its share of the felt hours (liveSeason competitionRoundHours: the unpaid hours over the reveals still to come, the crown among them), about 1.2h for the first round of a 16-person field. Sanctioned spread, not skipped time.
                check(f"K1-clock-jump-competition-round[{t['label']}]", True, f"+{gap:.1f}h: one staged competition round (its share of the felt hours, ORW-232)", "note")
            elif t.get("phase_before") == t.get("phase") == "veto-competition" and gap <= 1.5 and draw_voiced(t.get("text")):
                # ORW-281: the veto chip draw is its own morning mini ceremony and costs a ceremony's felt hours (~1h, daySchedule DURATION_CATEGORY "veto-draw": "ceremony"),
                # so the reply that voices the draw moves the clock about an hour. Sanctioned, not skipped time.
                check(f"K1-clock-jump-veto-draw[{t['label']}]", True, f"+{gap:.1f}h: the veto draw ceremony (ORW-281, about 1h)", "note")
            elif t.get("phase_before") == t.get("phase") == "hoh-competition" and gap <= 4.5 and t.get("part_before") and t.get("part_before") != (t.get("ds") or {}).get("finalHohPart"):
                check(f"K1-clock-jump-competition[{t['label']}]", True, f"+{gap:.1f}h: one part of the Final HOH played inside one message", "note")
            elif t.get("phase_before") != t.get("phase") and gap <= 4.5: check(f"K1-clock-jump-competition[{t['label']}]", True, f"+{gap:.1f}h as the phase moved {t.get('phase_before')} -> {t.get('phase')} (a beat played inside one message)", "note")
            else: check(f"K1-no-skipped-time[{t['label']}]", False, f"clock {base:.1f}h -> {a_:.1f}h (+{gap:.1f}h) on {t.get('msg')!r}: no bed message, not 8am, no runner move")
        if a_ is not None: prev = a_
    # K3 (ORW-258, Ryne: the evening ceremony NEEDS to happen in the evening): an event the schedule reports as due must fire within about 2 messages of being due.
    run_, last_ = 0, None
    for t in turns:
        ds_ = t.get("ds") or {}
        key_ = (ds_.get("next"), t.get("week"), t.get("phase"))
        if ds_.get("due") and ds_.get("next") in ("nominations", "veto-ceremony", "eviction") and not t.get("pending"):
            run_ = run_ + 1 if key_ == last_ else 1
            # eviction night is a staged event (vote, reveal, result, goodbyes): its `due` stays true through those steps, so it gets a longer allowance than the single-beat ceremonies
            if run_ == (9 if ds_.get("next") == "eviction" else 4): check(f"K3-due-evening-ceremony-unfired[{t['label']}]", False, f"{ds_.get('next')} has been due for {run_} messages without firing (clock {t.get('clock')})")
            last_ = key_
        else:
            run_, last_ = 0, None
    # (a) arrivals keep coming during the real premiere chat: never 6 messages in a row with the same count while more are still to come
    prem = [t for t in turns if t["label"].startswith("premiere-") and t.get("inside") is not None]
    if prem:
        full = a2_full_house(turns)
        run, worst, last = 0, 0, None
        for t in prem:
            if t.get("entrance_stage") not in (None, "entrances"): break  # everyone is in (the toast or later): a flat count is no longer a stall
            if full is not None and t["inside"] >= full: break  # the house is full: nobody is left to arrive, the circle is production's own beat (ORW-1524, called minutes after the last arrival), not an arrival stall
            run = run + 1 if t["inside"] == last else 0; worst = max(worst, run); last = t["inside"]
        check("A2-arrivals-progress", worst < 6 and (prem[-1]["inside"] > prem[0]["inside"] or (full is not None and prem[-1]["inside"] >= full)), f"inside went {prem[0]['inside']} -> {prem[-1]['inside']} over {len(prem)} premiere messages; longest flat stretch {worst} messages")
    # (c) no ceremony voiced before the engine committed it: before nominations the engine has no nominees and no HOH, so ritual cues are phantom
    for t in turns:
        if t["phase"] in ("premiere", "setup", "hoh-competition") and not t.get("nominees"):
            m = PHANTOM_CER_RE.search(t["text"])
            check(f"C4-no-phantom-ceremony[{t['label']}]", not m, f"ritual voiced with no nominees committed: {m.group(0)!r}" if m else "no ceremony voiced")
    # (d) a stated nominee pair must be the engine's pair
    for t in turns:
        if not t.get("nominees") or len(t["nominees"]) != 2: continue
        truth = {n.lower() for n in t["nominees"]}
        for rx in (PAIR_AFTER_RE, PAIR_BEFORE_RE):
            for m in rx.finditer(t["text"]):
                said = {m.group(1).lower(), m.group(2).lower()}
                same = all(any(x == n or x == n.split()[0] or n.startswith(x) for n in truth) for x in said)
                check(f"C5-nominee-names[{t['label']}]", same, f"narration names {sorted(said)}; engine nominees {sorted(truth)}")
    # (e) nobody speaks in the player's room unless the engine has them there (at the start or end of the turn - people can walk in or out within a reply)
    for t in turns:
        if t["phase"] in ("setup",) or t.get("room_end") is None or t.get("rooms_known") is False or ("rooms_known" not in t and not t.get("room_end")): continue  # an older report carries no rooms_known: an empty room there is missing data, not "alone"  # ORW-503: alone is a real answer and is still checked; only missing whereabouts data skips
        ok_names = {n.lower() for n in (t.get("room_start") or []) + (t.get("room_end") or [])}
        bad = sorted({n for n in SPEAKER_RE.findall(t["text"]) if n.lower() not in ok_names and not any(n.lower() == x or n.split()[0].lower() == x.split()[0] for x in ok_names)})
        check(f"C6-speakers-in-room[{t['label']}]", not bad, f"spoke in the player's room but the engine has them elsewhere: {bad}" if bad else "every speaker is in the room")
    for cid, ok_, detail_, sev_ in comp_findings(turns): check(cid, ok_, detail_, sev_)   # H1 (ORW-1582)
    for cid, ok_, detail_, sev_ in toast_findings(turns): check(cid, ok_, detail_, sev_)   # P2 (ORW-1129/1130/1573)
    for cid, ok_, detail_, sev_ in absent_prose_findings(turns): check(cid, ok_, detail_, sev_)   # C6b (ORW-249, ORW-1558)
    # T16 (Ryne, ORW-376): a stated house total counts the player.
    for t in turns:
        for sev, n, said, explicit in headcount_claims(t["text"]):
            truth = {c.get("house") for c in (t.get("counts_start"), t.get("counts")) if isinstance(c, dict) and isinstance(c.get("house"), int)}
            if not truth: continue
            rooms = {c.get("room") for c in (t.get("counts_start"), t.get("counts")) if isinstance(c, dict)}
            if n in truth or (not explicit and n in rooms): continue  # "all N of us" / "N of us" said in a room of N is the room's own "all of us" (headcountLines)
            check(f"T16-headcount-includes-the-player[{t['label']}]", False, f"reply says {said!r}; the engine has {sorted(truth)} in the house (the player included), {sorted(r for r in rooms if r is not None)} in the room", sev)
    held = [t for t in turns if t["label"].startswith("veto-morning") and t["phase"] == "veto-competition" and (t["ds"] or {}).get("due") is False]
    for t in held:
        m = COMP_PLAY_RE.search(t["text"])
        check(f"C1-no-pre-narrated-comp[{t['label']}]", not m, f"competition play narrated while the engine had not run it: {m.group(0)!r}" if m else "house talk only")
    draw = [t for t in turns if t["label"].startswith("veto-morning")]
    check("C2-draw-voiced", any(draw_voiced(t["text"]) for t in draw), "a veto-morning reply voices the draw")


# The vault note "Live Run Pass Bar" (the Auditor's) numbers the checks; the short tier's own ids map onto it here.
BAR_MAP = [("T1 real scene", {"T2", "T2b"}), ("T5 message answered", {"T1"}), ("T6 no machinery", {"T3"}), ("T9 time is honest", {"K1", "D1", "C3"}),
           ("T12 every houseguest toasts", {"T12"}), ("T13 zero clocks", {"T13"}), ("T16 headcounts include the player", {"T16"}),
           ("T17 a recap every bedtime (crossover)", {"T17", "N4"}), ("T19 the engine moves the player first (crossover)", {"T19"}), ("run level: reaches its end", {"G1", "G2"}), ("eviction night, forced entry (--eviction)", {"E1", "E2", "E3"}), ("production hold", {"P1"}), ("latency", {"T4", "T5"})]
NOT_COVERED = ["T2 phase match, T3 phantom outcome, T4 silent retcon, T7 hidden information, T8 choices through the card, T10 invented confession: read by hand from the transcript",
               "T15 the awake list, T18 naps, T20 early sleepers wake alone: need the full week or the widget",
               "T17 and T19 run only with --crossover",
               "eviction night and the finale: the short tier stops at the Week 1 veto morning"]
NOT_COVERED_CROSSOVER = "the finale and everything after Week 2's start: a `--crossover` run plays on through Week 1's eviction night into Week 2, no further"


def crossed_into_week_two(checks, turns=()):
    """True when the crossover really reached Week 2: its X0 check passed, or - for a `--rescore`, which keeps only the turns - its `cross-` turns were recorded with
    X0 holding (review of #2854: `cross-` turns are played even when X0 failed, so their labels alone prove nothing; older reports without the flag do not count)."""
    x0 = [c for c in checks if str(c.get("id", "")).startswith("X0-")]
    if x0:
        return all(c.get("ok") for c in x0)
    return any(str(t.get("label", "")).startswith("cross-") and t.get("x0_ok") is True for t in turns)


def rescore_x0(turns, check):
    """A `--rescore` restores the X0 verdict the crossover saved with its turns, so a run that never reached Week 2 cannot rescore as a pass."""
    flags = [t["x0_ok"] for t in turns if str(t.get("label", "")).startswith("cross-") and "x0_ok" in t]
    if flags:
        check("X0-reached-eviction-night", all(flags), "from the saved crossover turns (the live check's verdict)")


LIVE_ONLY_CHECKS = ("G1-", "G2-", "P1-")  # the checks only the live run can make (they read the engine as it plays); `score()` never recreates them


def keep_live_checks(saved, checks):
    """A `--rescore` keeps the live-only checks the saved report recorded (review of the ORW-109 rescore): a run that failed its production hold or never reached the veto morning
    cannot turn into a PASS by being re-scored, and a saved run error stays on the report."""
    for c in saved.get("checks") or []:
        if str(c.get("id", "")).startswith(LIVE_ONLY_CHECKS):
            checks.append(c)


def not_covered(checks, turns=()):
    """The coverage list for THIS run: a run whose crossover reached Week 2 did cover eviction night and Week 2's start."""
    if crossed_into_week_two(checks, turns):
        return NOT_COVERED[:-1] + [NOT_COVERED_CROSSOVER]
    return list(NOT_COVERED)


def _header(run_dir, turns):
    """The pass bar's report header: build, flags, time (UTC and Arizona), model, turns, spend. Each piece is read from what run_short.sh left in the run dir."""
    import datetime
    def _j(n):
        try:
            return json.load(open(f"{run_dir}/{n}"))
        except Exception:  # an absent file just leaves that line out
            return {}
    meta, spend, health = _j("meta.json"), _j("spend.json"), _j("health.json")
    now = datetime.datetime.now(datetime.timezone.utc); az = now - datetime.timedelta(hours=7)
    flags = health.get("flags") or {}
    on = sorted(k for k, v in flags.items() if v is True) if isinstance(flags, dict) else []
    spec = [f"- **{SPECTATOR_FINALE_NOTE}** (the player was a spectator at the finale)"] if spectator_finale_turns(turns) else []
    return spec + [f"- Build: `{meta.get('sha', '?')}` ({meta.get('ref', 'main')}); flags on: {', '.join(on) or 'n/a'}",
            f"- When: {now:%Y-%m-%d %H:%M} UTC / {az:%H:%M} Arizona; tier: short; model: {meta.get('model', '?')}",
            f"- Spend: ${spend.get('usd_estimate', '?')} of a ${meta.get('cap', '?')} cap", ""]


def write(run_dir, turns, checks, error):
    hard = [c for c in checks if not c["ok"] and c["severity"] == "fail"]; warn = [c for c in checks if not c["ok"] and c["severity"] == "warn"]
    verdict = "COULD NOT RUN" if error else ("FAIL" if hard else "PASS")
    json.dump({"verdict": verdict, "error": error, "checks": checks, "turns": turns, "cast_progress": CAST_PROGRESS["last"], "cast_progress_log": CAST_PROGRESS["log"]}, open(f"{run_dir}/report.json", "w"), indent=1)
    L = [f"# Live run (short tier) - {verdict}", ""] + _header(run_dir, turns) + [f"Turns played: {len(turns)}. Failing checks: {len(hard)}. Warnings: {len(warn)}." + (f" Could not run: {error}" if error else ""), ""]
    L += ["## Checked against the Live Run Pass Bar", ""] + [f"- {bar}: {', '.join(sorted({c['id'].split('[')[0] for c in checks if c['id'].split('[')[0].split('-')[0] in ids})) or '-'}" for bar, ids in BAR_MAP] + [""]
    L += ["## Not covered by the short tier", ""] + [f"- {x}" for x in not_covered(checks, turns)] + [""]
    if hard or warn:
        L += ["## Not passing", ""] + [f"- **{c['severity'].upper()}** `{c['id']}` - {c['detail']}" for c in hard + warn] + [""]
    L += ["## Every check", ""] + [f"- {'ok ' if c['ok'] else 'NO '} `{c['id']}` - {c['detail']}" for c in checks] + ["", "## Turns", ""]
    for t in turns:
        L += [f"### {t['label']} - {t['secs']}s - {t['clock']} - phase {t['phase']}", f"Player: {t['msg']}", "", "> " + t["text"][:700].replace("\n", "\n> "), ""]
    open(f"{run_dir}/report.md", "w").write("\n".join(L))


if __name__ == "__main__":
    main()

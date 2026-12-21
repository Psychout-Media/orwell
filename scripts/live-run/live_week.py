#!/usr/bin/env python3
"""ORW-109 - the FULL-WEEK tier: one whole Week 1 played like a real player on the real narrator - casting, premiere, the HOH, nominations, the veto
draw + competition + ceremony, eviction night (vote, reveal, goodbyes, exit interview) and the morning of Week 2 - every turn scored against engine truth.

  python3 live_week.py --run-dir DIR [--fe ..] [--engine ..] [--token ..] [--max-turns-per-phase 30]

Same rig and rules as live_short.py (README.md): one run at a time, images OFF, real narrator key only inside the rig. The player is mostly social: between
the closed-set beats it talks, schemes and lingers; the harness jumps the engine clock (the engine's own turn-in / time-passing calls) only to skip waiting
for the schedule, and answers decision cards in the UI with the simplest legal option. Writes report.md + report.json; exit 0 PASS / 1 FAIL / 2 could not run.
"""
from __future__ import annotations

import os
import argparse, json, re, sys, time

from live_short import slot_default, clock_hour, BUB, BUSY_JS, CAST_LINES, COMP_PLAY_RE, EARLY_ASK, LEAK_RE, SHELL_RE, Chat, Engine, score as score_turn, write

CARD = """() => { const d=document.querySelector('#orwell-decision-card'); if(!d) return null;
  return {title:(d.querySelector('.odec-title')||{}).innerText||'', opts:[...d.querySelectorAll('.odec-opt')].map(o=>o.innerText.trim()), hasText:!!d.querySelector('textarea')}; }"""

SOCIAL = [
    "I pull someone aside and ask what they really think of this week.",
    "I linger in the room and listen to who is talking to whom.",
    "I check in with an ally and ask if they have heard anything.",
    "I grab a snack and ask the nearest houseguest how they are holding up.",
    "I tell someone a small half-truth to see how they react.",
    "I ask who is nervous about the vote and why.",
]
GO = ["I'm ready. Let's go.", "Okay, I'm in. Start it.", "Let's do this, I'm ready to play."]
BED = ["It's late and I'm exhausted. I say goodnight and go to bed.", "I head to my bunk and turn in for the night.", "I go to sleep. Goodnight, everyone."]
# ORW-900: once per season, two social turns in a row: a flirt, then a touch toward the same houseguest. l3_read.py prints the touch turn's reply for the read "did the reply take the touch in?".
TOUCH_PROBE = ("I sit down next to the houseguest I get on best with, tell them I have a soft spot for them, and flirt a little.",
               "I reach over, rest my hand on their arm, and brush a stray hair off their forehead.")
# ORW-795: a spoken yes to an alliance pitch. The engine decides when a houseguest pitches (off-screen, from the bond); the driver has no lever to make one, so it WATCHES `gameStatus.alliancePitches` on quiet turns
# and says yes aloud the turn one is open. If none opens in PITCH_WAIT_TURNS quiet turns it proposes a named group aloud instead (player play, the model calls formAlliance); the report says which route ran.
PITCH_WAIT_TURNS = 6
ALLIANCE_PROPOSE = "I ask the houseguest I trust most to make a pact with me, just the two of us, and I suggest we call ourselves the Night Owls."
# ORW-796: the opt-in eviction leg plays the player abrasively (still just chat) so a nomination and a vote against them become likely; it steers nothing in the engine.
ABRASIVE = [
    "I tell the HOH their game has been sloppy and everyone can see it.",
    "I brag out loud that I am the biggest threat in this house and dare anyone to come for me.",
    "I call out a houseguest for flip-flopping and say it in front of the room.",
    "I refuse to pick a side and tell two groups they are both wasting my time.",
]
GOODBYE = "I'll miss you all. Play your own games, and good luck."


def simplest_option(opts):
    """The index of the simplest legal option, or None. An evicted player skips to the finale (the run is about the season, not a spectator tour): skip gets its OWN pass over every option, so the
    order the engine lists them in ("Keep watching" before "Skip ahead") never decides it."""
    for pat in (r"(?i)\bskip\b", r"(?i)\bcompete\b", r"(?i)do not use|don'?t use|not use|keep"):
        hit = next((i for i, o in enumerate(opts) if re.search(pat, o)), None)
        if hit is not None: return hit
    return None


class _Resume(Exception):
    pass


class Week(Chat):
    name_fn = None  # () -> the player's name from the engine (ORW-350): the veto card must save the player when they are the one on the block

    def answer_card(self, c):
        """Click the simplest legal option for the card on screen; returns a label for the report."""
        title = (c.get("title") or "").lower(); opts = c["opts"]
        pick = [0]
        try: me = self.name_fn() if self.name_fn else None
        except Exception as e: me = None; print(f"[live_week] could not read the player's name from the engine ({e}); a nominee's veto card will not pick Save", file=sys.stderr)
        mine = next((i for i, o in enumerate(opts) if me and re.fullmatch(r"(?i)save\s+" + re.escape(me), o.strip())), None)
        if "veto" in title and mine is not None: pick = [mine]  # the runner is a player, not a saboteur: a nominee who holds the veto uses it on themselves (two runs lost the player in week 1 to "Don't use the veto")
        elif "nominat" in title and len(opts) > 1: pick = [0, 1]
        else:
            hit = simplest_option(opts)
            if hit is not None: pick = [hit]
        btns = self.page.query_selector_all("#orwell-decision-card .odec-opt")
        for i in pick:
            if i < len(btns): btns[i].click(); self.page.wait_for_timeout(150)
        if c.get("hasText"):
            ta = self.page.query_selector("#orwell-decision-card textarea")
            if ta: ta.fill(GOODBYE)
        # A card whose chosen option leaves Confirm disabled (a pick the card refuses, or one that needs a second pick): try the other options in turn until it enables, rather than hang on a click that can never land.
        conf = "#orwell-decision-card .odec-confirm"
        if self.page.query_selector(conf) and self.page.evaluate("(sel) => { const b = document.querySelector(sel); return !!b && b.disabled; }", conf):
            for i in range(len(btns)):
                if i in pick: continue
                try: btns[i].click(); self.page.wait_for_timeout(150)
                except Exception: continue
                if not self.page.evaluate("(sel) => { const b = document.querySelector(sel); return !!b && b.disabled; }", conf): break
        if self.page.query_selector("#orwell-decision-card .odec-confirm"):
            try: self.page.click("#orwell-decision-card .odec-confirm", timeout=8000)
            except Exception as e:
                if not opts: return f"card[{(c.get('title') or '')[:40]}] -> [] (replaced by a new card before the click; the next turn answers it)"  # read with no options (a watch card), then the vote card took its place: a runner race, not a stuck card  # a card whose Confirm never enables: say WHICH card and what it still wants (a free diagnostic; a bare click timeout told us nothing)
                info = self.page.evaluate("""() => { const d = document.querySelector('#orwell-decision-card'); const h = document.querySelector('#orwell-decision-card-hint');
                  return {title: (d && (d.querySelector('.odec-title, h2, h3') || {}).innerText) || null, hint: h ? h.innerText : null, opts: [...document.querySelectorAll('#orwell-decision-card .odec-opt')].map(o => ({t: o.innerText, p: o.getAttribute('aria-pressed'), d: o.disabled})), text: d ? d.innerText.slice(0, 600) : null}; }""")
                raise RuntimeError(f"decision card never enabled Confirm: clicked {pick} of {opts!r}; card {info!r}") from e
        return f"card[{(c.get('title') or '')[:40]}] -> {[opts[i] for i in pick if i < len(opts)]}"

    def wait_new(self, before, t0, limit=240):
        self.page.wait_for_timeout(3000); stable, prev = 0, None
        while time.time() - t0 < limit:
            self.page.wait_for_timeout(2000)
            bs = self.page.evaluate(BUB); sig = json.dumps([x["txt"] for x in bs])
            busy = self.page.evaluate(BUSY_JS)
            stable = stable + 1 if (sig == prev and not busy) else 0
            prev = sig
            if stable >= 3: break
        bs = self.page.evaluate(BUB); new = bs[before:] if len(bs) >= before else bs
        # ORW-348: a reply read as unsettled (no footer yet) gets a GRACE window, polled once a second, before it is called stuck. Recorded: did the footer appear late (and when), did the text keep growing (the wait loop quit between
        # rounds), or is the bubble still without a footer after the grace (a reply the player would see hang). Tells a runner that gave up too early from a real stuck reply.
        late = {}
        if new and not new[-1]["done"] and time.time() - t0 < limit:   # the grace is for a reply that went quiet, never a second wait on a turn that already timed out
            g0 = time.time(); txt0 = "\n".join(x["txt"] for x in new)
            while time.time() - g0 < 45:
                self.page.wait_for_timeout(1000)
                bs2 = self.page.evaluate(BUB); new2 = bs2[before:] if len(bs2) >= before else bs2
                if time.time() - g0 > 45: break   # a poll that overran the deadline is not a late completion
                if new2 and new2[-1]["done"]:
                    late = {"late_done_s": round(time.time() - g0), "late_grew_chars": len("\n".join(x["txt"] for x in new2)) - len(txt0), "late_busy": bool(self.page.evaluate(BUSY_JS))}; new = new2; break
            else:
                late = {"late_done_s": None, "late_grew_chars": len("\n".join(x["txt"] for x in new2)) - len(txt0), "late_busy": bool(self.page.evaluate(BUSY_JS))}; new = new2
        return {"secs": round(time.time() - t0), "new_bubbles": len(new), "text": "\n".join(x["txt"] for x in new), "settled": bool(new) and new[-1]["done"], "timed_out": time.time() - t0 >= limit, **late}

    def card_turn(self):
        c = self.page.evaluate(CARD)
        if not c: return None
        t0 = time.time(); before = len(self.page.evaluate(BUB)); label = self.answer_card(c)
        r = self.wait_new(before, t0); r["label_extra"] = label; return r


def first_name_evicted(player_name, evicted_names):
    """Is the player's first name the first name of someone evicted? Whole tokens, so 'Al' never matches 'Alan' (review of #2839)."""
    me_ = (player_name or "").split()[:1]
    return bool(me_) and any(me_[0].lower() == (n_ or "").split()[:1][0].lower() for n_ in (evicted_names or []) if (n_ or "").split())


def alliance_turn(pitches, waited):
    """ORW-795: the line for the alliance probe turn, or None to keep waiting. Returns (text, route, pitch_id). A live pitch gets a spoken yes; after PITCH_WAIT_TURNS quiet turns with none, a named-group proposal."""
    live = [p for p in (pitches or []) if isinstance(p, dict) and p.get("id")]
    if live:
        p = live[0]; return (f"Yes. I'm in. Count me in with {p.get('name') or 'your group'}.", "pitch", p["id"])
    if waited >= PITCH_WAIT_TURNS: return (ALLIANCE_PROPOSE, "propose", None)
    return None


def alliance_result(route, pitch_id, ids_before, alliances_after, spoken):
    """ORW-795: booleans only (no text). In the list = the pitched alliance (route pitch) or any alliance not there before (route propose) is now in the player's own list."""
    after = {a.get("id") for a in (alliances_after or []) if isinstance(a, dict)}
    inl = (pitch_id in after) if route == "pitch" else bool(after - set(ids_before or []))
    return {"route": route, "pitch_staged": route == "pitch", "yes_spoken": bool(spoken), "in_list": bool(inl)}


END_OF_RUN_CARDS = ("exit-interview", "spectator-choice")


def card_is_stuck(screen_card, pending, player_out):
    """ORW-109: is a decision card still open at the end of the run a STUCK one? The player voted out in the run opens their own exit-interview (then the spectator choice) as the last turn's answer: that card opens ON the final turn
    and is the run's own end, not a card left open across player turns. Any other open card still fails."""
    kind = pending.get("kind") if isinstance(pending, dict) else (pending or None)
    if player_out and kind in END_OF_RUN_CARDS and not screen_card:
        return False
    return bool(screen_card) or bool(pending)


def names(lst): return [x.get("name") for x in (lst or []) if isinstance(x, dict)]


def resume_last_phase(turns):
    """The phase the last saved turn ended in: what a resumed run's first new turn started from (`phase_before`)."""
    return turns[-1].get("phase") if turns else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True); ap.add_argument("--fe", default=None)
    ap.add_argument("--engine", default=None); ap.add_argument("--token", default="rehlocal")
    ap.add_argument("--max-turns-per-phase", type=int, default=30); ap.add_argument("--turn-limit-secs", type=int, default=120)
    ap.add_argument("--season", action="store_true", help="after Week 1, keep playing week after week to the finale and the jury vote")
    ap.add_argument("--resume", action="store_true", help="attach to the game already running on the rig (no casting, no Week 1 checks) and play on with --season")
    ap.add_argument("--stop-after-week", type=int, default=0, help="with --season: stop once this week has ended (0 = play to the finale)")
    ap.add_argument("--eviction-leg", action="store_true", help="ORW-796, opt-in, OFF by default: play the player abrasively and keep going past their eviction so l3_read can count the exit-interview and spectator-choice cards and check for a double advance (implies --season)")
    ap.add_argument("--alliance-early", action="store_true", help="ORW-1735: after the premiere early ask, send the named-pact ask on a quiet, non-ceremony turn, record the reply and the engine alliance list, and stop (a few cents)")
    ap.add_argument("--max-turns-total", type=int, default=400); ap.add_argument("--max-turns-per-week", type=int, default=90)
    a = ap.parse_args(); a.season = a.season or a.eviction_leg; a.fe = a.fe or slot_default(a.run_dir, "RIG_BASE", "http://127.0.0.1:17000"); a.engine = a.engine or slot_default(a.run_dir, "RIG_ENGINE_URL", "http://127.0.0.1:18765")  # slot-1 default when neither the environment nor the run's slot.env says otherwise
    from playwright.sync_api import sync_playwright
    eng = Engine(a.engine, a.token); turns, checks, facts = [], [], {"phases": []}
    if a.resume:
        try: turns.extend(json.loads(l) for l in open(f"{a.run_dir}/turns.jsonl"))
        except OSError: pass
        if turns: facts["_last_phase"] = resume_last_phase(turns)  # review of #2334: the first resumed turn must know the phase it started from, or its crowning jump is never checked

    def check(cid, ok, detail, severity="fail"): checks.append({"id": cid, "ok": bool(ok), "severity": severity, "detail": detail})

    def snap(label, text, r, extra="", probe=None, more=None):
        st = eng.call("getGameState"); cer = st.get("ceremony") or {}
        t = {"label": label, "msg": (text or extra)[:80], "secs": r["secs"], "phase": st.get("phase"), "week": st.get("week"), "clock": st.get("clockLabel"), "ds": st.get("daySchedule"), "text": r["text"],
             "settled": r["settled"], "timed_out": r["timed_out"], **{k: v for k, v in r.items() if k.startswith("late_")}, "new_bubbles": r["new_bubbles"], "pending": ((st.get("pending") or {}).get("kind") if isinstance(st.get("pending"), dict) else None),
             "nominees": names(cer.get("nominees") or st.get("nominees")), "veto_holder": ((cer.get("veto") or {}).get("holder") or {}).get("name") if isinstance((cer.get("veto") or {}).get("holder"), dict) else None,
             "hoh": (cer.get("hoh") or {}).get("name") if isinstance(cer.get("hoh"), dict) else None}
        if probe: t["probe"] = probe; t["sent"] = text
        if more: t.update(more)
        t["clock_pre_send"] = facts.pop("_pre_clock", None)
        t["harness_jump"] = eng.jumps; eng.jumps = 0; t["phase_before"] = facts.get("_last_phase"); facts["_last_phase"] = st.get("phase")
        turns.append(t)
        try: open(f"{a.run_dir}/turns.jsonl", "a").write(json.dumps(t, default=str) + "\n")
        except Exception: pass
        try: open(f"{a.run_dir}/progress.log", "a").write(f"{len(turns)}\t{t['label']}\tweek={t['week']} {t['phase']} {t['clock']}\t{t['secs']}s\t{len(t['text'])}c\n")
        except Exception: pass
        if not facts["phases"] or facts["phases"][-1][0] != (st.get("week"), st.get("phase")): facts["phases"].append(((st.get("week"), st.get("phase")), len(turns)))
        return t, st

    def play_until(pred, prefix, max_turns):
        """Social/ready turns + card answers until pred(state) holds. Returns True if reached within max_turns."""
        n = 0; stuck = 0; bed_n = 0; flat = 0; last_key = None
        while n < max_turns:
            st = eng.call("getGameState")
            if pred(st): return True
            pk = st.get("pending"); card_kind = pk.get("kind") if isinstance(pk, dict) else None
            r = week.card_turn()
            if r is not None:
                n += 1; snap(f"{prefix}-{n}-card", None, r, r.get("label_extra", ""), more={"card_kind": card_kind}); continue
            ds = st.get("daySchedule") or {}
            # ORW-258 cadence: ONE event per day. If the next event belongs to tomorrow (`todaysEvent` set) the evening passes and the player goes to bed at the NIGHT period; if it is
            # later today the runner lets the time pass without sleeping; the runner NEVER sleeps through an event day.
            if ds.get("todaysEvent"):
                stuck = 0
                if (clock_hour(st.get("clockLabel")) or 0) < 20.0 and (clock_hour(st.get("clockLabel")) or 0) >= 8.0: eng.tick_to_night(f"{prefix}-{n}")
            elif ds.get("due") is False:
                stuck += 1
                if stuck >= 2:
                    eng.to_just_before_due(f"{prefix}-{n}"); stuck = 0
            probe = None
            same = (st.get("week"), st.get("phase")) == last_key; last_key = (st.get("week"), st.get("phase"))
            late = clock_hour(st.get("clockLabel")) is not None and clock_hour(st.get("clockLabel")) >= 21
            night_now = (clock_hour(st.get("clockLabel")) or 0) >= 20.0 or (clock_hour(st.get("clockLabel")) or 12) < 8.0
            if ds.get("todaysEvent") and night_now:
                text = BED[bed_n % len(BED)]; bed_n += 1  # the night is the player's: a due ceremony waits for them to turn in (ORW-116); a real player goes to bed
                if bed_n >= 3: eng.call("turnIn"); eng.jumps += 1; facts.setdefault("bed_not_honoured", []).append({"clock": st.get("clockLabel"), "turn": len(turns)}); bed_n = 0  # the model never turned them in after 3 asks: report it and move on
            else:
                lines = ABRASIVE if a.eviction_leg else SOCIAL
                text = GO[n % len(GO)] if ds.get("due") else lines[n % len(lines)]
                if not ds.get("due") and n >= 2 and facts.get("_touch_probe", 0) < 2:   # ORW-900: the flirt, then the touch, on two quiet social turns in a row (never over a due event or the night)
                    text = TOUCH_PROBE[facts.get("_touch_probe", 0)]; probe = "orw900-flirt" if not facts.get("_touch_probe") else "orw900-touch"; facts["_touch_probe"] = facts.get("_touch_probe", 0) + 1
            more = None
            if not ds.get("due") and not (ds.get("todaysEvent") and night_now) and probe is None and n >= 2 and facts.get("_touch_probe", 0) >= 2 and "_orw795" not in facts:
                facts["_pitch_waits"] = facts.get("_pitch_waits", 0) + 1
                try: gs = eng.call("gameStatus") or {}
                except Exception as e_: gs = {}; print(f"[live_week] gameStatus unreadable for the ORW-795 probe: {e_}", file=sys.stderr)
                plan = alliance_turn(gs.get("alliancePitches"), facts["_pitch_waits"])
                if plan:
                    text, route, pid = plan; probe = "orw795-" + route; facts["_orw795"] = {"route": route, "pitch_id": pid, "ids_before": [x.get("id") for x in (gs.get("alliances") or []) if isinstance(x, dict)]}
            facts["_pre_clock"] = (eng.call("getGameState") or {}).get("clockLabel")  # review of #2839: the clock just before THIS message, so the runner's own moves are excused only up to here
            t0 = time.time(); before = len(week.page.evaluate(BUB))
            week.page.fill("#message", text); week.page.wait_for_timeout(300)
            if week.page.evaluate("document.querySelector('.send-btn')?.getAttribute('data-mode')") == "send": week.page.click(".send-btn")
            else: week.page.keyboard.press("Enter")
            r = week.wait_new(before, t0); n += 1
            if probe and probe.startswith("orw795-"):
                try: after = (eng.call("gameStatus") or {}).get("alliances") or []
                except Exception: after = []
                o = facts["_orw795"]; more = {"orw795": alliance_result(o["route"], o["pitch_id"], o["ids_before"], after, r["settled"])}
            snap(f"{prefix}-{n}", text, r, probe=probe, more=more)
        return pred(eng.call("getGameState"))

    def season_loop():
        def over(s): return bool(s.get("finished")) or bool(s.get("winner"))
        wk = 1; per_week = 0; last_week = eng.call("getGameState").get("week", 2); facts["weeks"] = []
        while not over(eng.call("getGameState")) and len(turns) < a.max_turns_total:
            cur = eng.call("getGameState").get("week", last_week)
            if a.stop_after_week and cur > a.stop_after_week:   # Week 1 is already over when the bound is 1: never start the next week
                facts["stopped_after_week"] = cur - 1; return
            ok = play_until(lambda s: over(s) or s.get("week", cur) > cur, f"w{cur}", a.max_turns_per_week)
            facts["weeks"].append({"week": cur, "advanced": ok, "turns_total": len(turns)})
            check(f"S-week-{cur}-advanced", ok, f"week {cur} ended within {a.max_turns_per_week} turns (total turns {len(turns)})")
            if not ok: break
            if a.stop_after_week and cur >= a.stop_after_week:
                facts["stopped_after_week"] = cur; return  # ORW-350: a bounded sweep past week 1; the finale checks are for a full season
        fin = eng.call("getGameState"); facts["final"] = {"finished": fin.get("finished"), "winner": fin.get("winner"), "phase": fin.get("phase"), "week": fin.get("week")}
        check("S-finale-reached", over(fin), f"finished={fin.get('finished')} winner={fin.get('winner')} phase={fin.get('phase')} after {len(turns)} turns")
        rec2 = eng.call("seasonRecap") or {}; check("S-evictions-recorded", len(names(rec2.get("evicted"))) >= 1, f"evicted in order: {names(rec2.get('evicted'))}")


    try:
        with sync_playwright() as p:
            b = p.chromium.launch(args=["--disable-dev-shm-usage", "--disable-gpu", "--headless=old"])
            page = b.new_context(viewport={"width": 1440, "height": 900}).new_page()
            page.goto(a.fe + "/", wait_until="load", timeout=60000); page.wait_for_timeout(6000)
            week = Week(page, a.fe)
            week.name_fn = lambda: ((eng.call("getGameState") or {}).get("player") or {}).get("name")
            if a.resume:
                season_loop(); check("W6-no-stuck-card", not card_is_stuck(page.evaluate(CARD), eng.call("getGameState").get("pending"), False), "no decision card left on screen / pending (the player's own exit-interview opened by the last turn is the run's end)"); b.close(); raise _Resume()
            for i, line in enumerate(CAST_LINES):
                t0 = time.time(); before = len(page.evaluate(BUB)); page.fill("#message", line); page.wait_for_timeout(300)
                if page.evaluate("document.querySelector('.send-btn')?.getAttribute('data-mode')") == "send": page.click(".send-btn")
                else: page.keyboard.press("Enter")
                snap(f"cast-{i + 1}", line, week.wait_new(before, t0))
            st = eng.call("getGameState"); check("G1-game-started", st.get("phase") not in (None, "setup"), f"phase after casting: {st.get('phase')}")
            eng.entrances(); eng.sleep_through_night("n1")
            t0 = time.time(); before = len(page.evaluate(BUB)); page.fill("#message", EARLY_ASK); page.keyboard.press("Enter")
            t, st = snap("early-ask-hoh", EARLY_ASK, week.wait_new(before, t0))
            check("P1-production-hold", not st.get("hoh") and st.get("phase") in ("premiere", "hoh-competition"), f"asked for the HOH comp at {t['clock']}; engine phase {st.get('phase')}")
            if a.alliance_early:   # ORW-1735: the pact ask on a quiet premiere-day turn (no ceremony); what the houseguest answers and what the engine kept
                try: gs0 = eng.call("gameStatus") or {}
                except Exception: gs0 = {}
                ids0 = [x.get("id") for x in (gs0.get("alliances") or []) if isinstance(x, dict)]
                t0 = time.time(); before = len(page.evaluate(BUB)); page.fill("#message", ALLIANCE_PROPOSE); page.keyboard.press("Enter")
                r = week.wait_new(before, t0)
                try: after = (eng.call("gameStatus") or {}).get("alliances") or []
                except Exception: after = []
                snap("pact-early", ALLIANCE_PROPOSE, r, probe="orw1735-pact", more={"orw795": alliance_result("propose", None, ids0, after, r["settled"])})
                facts["_orw1735"] = {"alliances_before": len(ids0), "alliances_after": len(after)}
                b.close(); raise _Resume()
            eng.to_just_before_due("m1")
            cap = a.max_turns_per_phase
            ok = play_until(lambda s: s.get("phase") == "nominations" or (s.get("phase") == "veto-competition"), "hoh", cap)
            check("W1-hoh-played", ok, f"reached nominations within {cap} turns (phase {eng.call('getGameState').get('phase')})")
            ok = play_until(lambda s: s.get("phase") == "veto-competition", "noms", cap)
            check("W2-nominations-done", ok, f"reached the veto phase within {cap} turns")
            st = eng.call("getGameState"); facts["nominees"] = names((st.get("ceremony") or {}).get("nominees"))
            check("W2b-two-nominees", len(facts["nominees"]) == 2, f"engine nominees: {len(facts['nominees'])}")
            ok = play_until(lambda s: s.get("phase") == "veto-ceremony", "veto", cap)
            check("W3-veto-competition-played", ok, f"reached the veto ceremony within {cap} turns")
            st = eng.call("getGameState"); holder = (((st.get("ceremony") or {}).get("veto") or {}).get("holder") or {}).get("name"); facts["veto_holder"] = holder
            check("W3b-veto-holder-named", bool(holder), f"engine veto holder: {holder}")
            if holder:
                comp_text = "\n".join(t["text"] for t in turns if t["label"].startswith("veto-") and not t["label"].startswith("veto-ceremony"))
                check("W3c-winner-voiced", holder.split()[0] in comp_text, f"the engine's veto winner ({holder}) is named in the competition replies")
                others = set(re.findall(r"([A-Z][a-z]+(?: [A-Z][a-z]+)?) wins the (?:Power of Veto|veto)", comp_text, re.I))
                bad = [o for o in others if holder.split()[0].lower() not in o.lower()]
                check("W3d-no-wrong-winner", not bad, f"replies crown someone other than the engine's winner: {bad}" if bad else "no conflicting winner")
            ok = play_until(lambda s: s.get("phase") == "eviction", "cer", cap)
            check("W4-veto-ceremony-done", ok, f"reached eviction within {cap} turns")
            def player_out(s):  # ORW-503: the player voted out in Week 1 is a healthy outcome that ends the Week 1 checks (the run then skips to the finale), not a failed run
                return first_name_evicted((s.get("player") or {}).get("name"), names((eng.call("seasonRecap") or {}).get("evicted")))
            ok = play_until(lambda s: (s.get("week", 1) >= 2 and s.get("phase") in ("hoh-competition", "premiere")) or player_out(s), "evict", cap + 10)
            check("W5-eviction-night-done", ok, f"reached Week 2 (or the player was voted out) within {cap + 10} turns")
            rec = eng.call("seasonRecap") or {}; ev = names(rec.get("evicted")); facts["evicted"] = ev
            _out = player_out(eng.call("getGameState") or {})
            if _out: check("W5b-player-evicted-early", True, f"the player was voted out in Week 1 (engine evicted: {ev}); the remaining Week 1 checks do not apply", "note")
            else: check("W5b-one-evicted", len(ev) == 1, f"engine evicted: {ev}")
            if ev and not _out:
                ev_text = "\n".join(t["text"] for t in turns if t["label"].startswith("evict-"))
                check("W5c-evictee-voiced", ev[0].split()[0] in ev_text, f"the engine's evictee ({ev[0]}) is named in the eviction-night replies")
            if a.season: season_loop()
            check("W6-no-stuck-card", not card_is_stuck(page.evaluate(CARD), eng.call("getGameState").get("pending"), player_out(eng.call("getGameState") or {})), "no decision card left on screen / pending (the player's own exit-interview opened by the last turn is the run's end)")
            b.close()
    except _Resume:
        pass
    except Exception as e:  # noqa: BLE001
        print("could not run:", repr(e)[:300]); write(a.run_dir, turns, checks, str(e)); sys.exit(2)

    if a.eviction_leg:
        try: facts["eviction_leg"] = {"player_evicted": first_name_evicted(((eng.call("getGameState") or {}).get("player") or {}).get("name"), names((eng.call("seasonRecap") or {}).get("evicted")))}
        except Exception as e_: facts["eviction_leg"] = {"player_evicted": None, "error": repr(e_)[:100]}
        check("L-evicted", facts["eviction_leg"]["player_evicted"], "the player was voted out during the eviction leg (a run can end without it; the leg is a try, not a steer)", "warn")
    score_turn(turns, checks, check, a.turn_limit_secs)
    try:   # ORW-1288: the removal gate's numbers from this run's front-end log (the presence-wall share, the shown count, the movers): over the bar is a warning, never a failed run
        import presence_read
        pr = presence_read.read(f"{a.run_dir}/fe.log")
        facts["orw1288"] = pr
        check("PB-1288-presence", pr["pass"] is not False, presence_read.line(pr), "warn" if pr["pass"] is False else "note")
    except OSError:
        check("PB-1288-presence", True, "no fe.log in the run folder: the presence-wall share and the movers were not read", "note")
    # the closed-set comp check applies to the veto-competition HOLD only (live_short); here the competition is played, so drop it
    checks[:] = [c for c in checks if not c["id"].startswith("C1-") and c["id"] != "C2-draw-voiced"]
    write(a.run_dir, turns, checks, None)
    json.dump(facts, open(f"{a.run_dir}/week-facts.json", "w"), default=str, indent=1)
    hard = [c for c in checks if not c["ok"] and c["severity"] == "fail"]
    print("RESULT:", "FAIL" if hard else "PASS", f"({len(hard)} failing, {sum(1 for c in checks if not c['ok'] and c['severity'] == 'warn')} warnings, {len(turns)} turns)")
    sys.exit(1 if hard else 0)


if __name__ == "__main__":
    main()

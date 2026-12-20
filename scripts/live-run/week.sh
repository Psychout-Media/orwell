#!/usr/bin/env bash
# ORW-332 / ORW-344: ONE whole Week 1 (casting to the morning of Week 2) on the real narrator, on rig slot RIG_SLOT (default 1), under a SPEND CAP. Prints one line:
#   LIVE-WEEK PASS|FAIL|COULD-NOT-RUN|CAPPED <sha> <report path>      exit 0 pass, 1 fail, 2 could not run, 3 busy, 4 capped (the spend cap stopped it).
#   RIG_SLOT=2 RIG_SPEND_CAP=3 scripts/live-run/week.sh [REF]
#   RIG_WEEKS=N ... play on through week N (default 1 = Week 1 only; the cap and the checks run the same)
#   RIG_DRY=1 ...   a DRY stage: stand the slot up, check the front end and the engine answer, tear it down. No driver, no model calls, nothing spent.
# One run per slot at a time (flock on the slot's lock). Reads the narrator key only inside the kit's stage script; never prints it. Extra branches: MERGE_BRANCHES / MERGE_PR as the kit.
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); KIT=${ORWELL_KIT:-$HERE/../rehearsal-kit}; . "$KIT/slot.sh"
STATE=$RIG_STATE_DIR; mkdir -p "$STATE"; REF=${1:-main}; CAP=${RIG_SPEND_CAP:-3}
python3 -c 'import sys; c=float(sys.argv[1]); import math; assert math.isfinite(c) and c>0' "$CAP" 2>/dev/null || { echo "LIVE-WEEK COULD-NOT-RUN RIG_SPEND_CAP must be a positive number (got '$CAP'); nothing was started"; exit 2; }   # fail closed: never a paid run without a working guard
case "${RIG_WEEKS:-1}" in ''|*[!0-9]*|0|????*) echo "LIVE-WEEK COULD-NOT-RUN RIG_WEEKS must be a positive integer of at most 3 digits (got '${RIG_WEEKS:-}'); nothing was started"; exit 2;; esac   # validated before anything is staged or spent
exec 9>"$RIG_LOCK"; flock -n 9 || { echo "LIVE-WEEK BUSY (another live run holds rig slot $RIG_SLOT)"; exit 3; }
git -C "$RIG_HOME/orwell" fetch -q origin "$REF" || { echo "LIVE-WEEK COULD-NOT-RUN fetch failed"; exit 2; }
SHA=$(git -C "$RIG_HOME/orwell" rev-parse --short=8 "origin/$REF")
PRE_PTR=$(cat "$RIG_RUN_PTR" 2>/dev/null || true)
_kill_ours() { local pid; pid=$(cat "$1" 2>/dev/null); [ -n "$pid" ] && tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null | grep -qE "$2" && kill "$pid" 2>/dev/null; return 0; }   # signal a pid only while its command line still looks like ours (a reused pid is left alone)
trap '_kill_ours "${RUN:-/nonexistent}/spend.pid" spend_guard; _kill_ours "${RUN:-/nonexistent}/driver.pid" live_week; [ -n "${RUN:-}" ] && "$KIT/stop.sh" >/dev/null 2>&1' INT TERM   # an interrupted run never leaves its rig or its guard behind
if ! STAGE_REF="$REF" "$KIT/stage2.sh" > "$STATE/stage$RIG_SUFFIX.log" 2>&1; then
  echo "LIVE-WEEK COULD-NOT-RUN $SHA stage failed (see $STATE/stage$RIG_SUFFIX.log)"
  [ "$(cat "$RIG_RUN_PTR" 2>/dev/null || true)" != "$PRE_PTR" ] && "$KIT/stop.sh" >/dev/null 2>&1   # stop only a run THIS stage created, never the one the pointer named before
  exit 2
fi
RUN=$(cat "$RIG_RUN_PTR")
python3 - <<P || { echo "LIVE-WEEK COULD-NOT-RUN $SHA could not switch images off"; "$KIT/stop.sh" >/dev/null 2>&1; exit 2; }
import json
f="$WT/frontend/data/settings.json"; d=json.load(open(f)); d["image_gen_enabled"]=False; d["game_one_check_capture"]=True; json.dump(d,open(f,"w"))
P
if [ "${RIG_DRY:-0}" = 1 ]; then
  FE=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$RIG_BASE/api/orwell/status"); EN=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -H "x-orwell-token: rehlocal" "$RIG_ENGINE_URL/health")
  "$KIT/stop.sh" >/dev/null 2>&1
  echo "LIVE-WEEK DRY slot=$RIG_SLOT $SHA fe=$FE engine=$EN run=$RUN"; [ "$FE" = 200 ] && [ "$EN" = 200 ]; exit $?
fi
TMPDIR=${TMPDIR:-$RIG_HOME/.cache/a9chrome-tmp}; mkdir -p "$TMPDIR"; export TMPDIR
PY=${ORWELL_PY:-$RIG_HOME/orwell/frontend/.venv/bin/python3}; LLMIO="$WT/frontend/data/llm-io.jsonl"
python3 "$KIT/spend_guard.py" "$LLMIO" "$CAP" "$RUN" > "$RUN/spend-guard.out" 2>&1 & echo $! > "$RUN/spend.pid"
sleep 2; kill -0 "$(cat "$RUN/spend.pid")" 2>/dev/null || { echo "LIVE-WEEK COULD-NOT-RUN $SHA the spend guard did not stay alive (see $RUN/spend-guard.out); the paid driver was not started"; "$KIT/stop.sh" >/dev/null 2>&1; exit 2; }
EXTRA=""; [ "${RIG_WEEKS:-1}" -gt 1 ] && EXTRA="--season --stop-after-week $RIG_WEEKS"   # RIG_WEEKS=3: Week 1 then weeks 2 and 3 (ORW-350), stopping when week 3 ends
"$PY" "$HERE/live_week.py" --fe "$RIG_BASE" --engine "$RIG_ENGINE_URL" --run-dir "$RUN" $EXTRA ${RIG_LIVE_WEEK_ARGS:-} > "$RUN/live_week.out" 2>&1 & echo $! > "$RUN/driver.pid"
DPID=$(cat "$RUN/driver.pid"); SPID=$(cat "$RUN/spend.pid")
( while kill -0 "$DPID" 2>/dev/null; do kill -0 "$SPID" 2>/dev/null || { kill "$DPID" 2>/dev/null; echo guard-died > "$RUN/GUARD-DIED"; break; }; sleep 2; done ) &   # a dead guard must never leave the paid driver uncapped
WATCH=$!
wait "$DPID"; RC=$?
kill "$WATCH" 2>/dev/null
_kill_ours "$RUN/spend.pid" spend_guard
python3 "$KIT/spend_guard.py" "$LLMIO" "$CAP" "$RUN" --once >/dev/null 2>&1   # a final spend.json
(cd "$KIT" && python3 rig_stats.py "$LLMIO" "$RUN" >/dev/null 2>&1)
# ORW-1274 (TC-0.15 criterion 3): have the still-running front end classify this week's shown replies (the same ops flag the admin page drops), then keep the result and the lines in the run folder so
# l3_read can show the recorded share. Bounded: 300 replies at most (ORWELL_NEWFACTS_MAX_REPLIES), a utility-model call each, and it waits at most NF_WAIT seconds. RIG_NEWFACTS=0 skips it.
NF_DIR="$WT/frontend/data/ops"
if [ "${RIG_NEWFACTS:-1}" != 0 ] && [ -d "$WT/frontend/data" ]; then
  mkdir -p "$NF_DIR"; rm -f "$NF_DIR/newfacts-result.json"; : > "$NF_DIR/newfacts-requested"
  NF_WAIT=${RIG_NEWFACTS_WAIT:-600}; nf=0
  while [ ! -s "$NF_DIR/newfacts-result.json" ] && [ "$nf" -lt "$NF_WAIT" ]; do sleep 5; nf=$((nf + 5)); done
  [ -s "$NF_DIR/newfacts-result.json" ] && cp "$NF_DIR/newfacts-result.json" "$RUN/newfacts-result.json" 2>/dev/null
  [ -f "$WT/frontend/data/ttfw.jsonl" ] && cp "$WT/frontend/data/ttfw.jsonl" "$RUN/ttfw.jsonl" 2>/dev/null   # the report finds newfacts.jsonl beside the timing file
  [ -f "$WT/frontend/data/newfacts.jsonl" ] && cp "$WT/frontend/data/newfacts.jsonl" "$RUN/newfacts.jsonl" 2>/dev/null
  [ -s "$RUN/newfacts-result.json" ] || echo "newfacts: no result after ${NF_WAIT}s" >> "$RUN/newfacts-missing.txt"
fi
# ORW-1737: the one-check capture and the call archive live in the slot's data dir, which the NEXT stage on this slot wipes: keep them in the run folder (the 13:00 week's capture was gone by the time it was read)
for f in one-check-capture.jsonl llm-io.jsonl; do [ -f "$WT/frontend/data/$f" ] && cp "$WT/frontend/data/$f" "$RUN/$f" 2>/dev/null; done
"$KIT/stop.sh" >/dev/null 2>&1
[ -f "$RUN/GUARD-DIED" ] && { echo "LIVE-WEEK COULD-NOT-RUN $SHA the spend guard died mid-run; the driver was stopped ($RUN)"; exit 2; }
if [ -f "$RUN/SPEND-CAP-HIT" ] && [ ! -f "$RUN/report.md" ]; then echo "LIVE-WEEK CAPPED $SHA $RUN/spend.json (spend cap \$$CAP hit; the driver was stopped before it wrote a report; see also $RUN/rig-stats.md)"; exit 4; fi
case $RC in 0) V=PASS;; 1) V=FAIL;; *) V=COULD-NOT-RUN;; esac
echo "LIVE-WEEK $V $SHA $RUN/report.md"; exit $RC

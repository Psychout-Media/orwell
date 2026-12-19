#!/usr/bin/env bash
# ORW-109: the "after every dev update" trigger for the short tier. Dev auto-deploys main, so a new origin/main sha IS a dev update. Every POLL seconds
# (default 600) this fetches main and, when the sha is new, runs the short tier on rig slot RIG_SLOT (default 2) under the spend cap (RIG_SPEND_CAP, default
# $0.50). Each run's one verdict line is appended to $STATE/watch-<slot>.log (watch-2.log on the default slot 2, watch.log on slot 1; LIVE-SHORT PASS|FAIL|CAPPED|COULD-NOT-RUN <sha> <report path>), which the agent on
# watch reads to post the report on the board and card each FAIL the same day. A busy slot (another run holds it) is retried on the next poll, and so is a poll made while the 1-minute load average is over LOAD_CAP (default 12; ORW-879, ORW-109).
# Budget (ORW-109): at most MAX_RUNS_PER_DAY runs (default 4) per LOCAL calendar day and at least MIN_GAP_MINUTES (default 180) between run starts. Main takes about 25 merges a day, so a poll never
# runs once per merge: every run tests the NEWEST main tip, and the shas merged in between are skipped (covered by the tip that contains them).
#   RIG_SLOT=2 scripts/live-run/dev_watch.sh            # loop forever
#   RIG_SLOT=2 scripts/live-run/dev_watch.sh --once     # one poll (a cron line can call this)
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); export RIG_SLOT=${RIG_SLOT:-2}; KIT=${ORWELL_KIT:-$HERE/../rehearsal-kit}; . "$KIT/slot.sh"
STATE=$RIG_STATE_DIR; mkdir -p "$STATE"; LOG="$STATE/watch$RIG_SUFFIX.log"; POLL=${POLL:-600}
STOP=0; trap 'STOP=1' TERM INT   # a kill during a run waits for that run's verdict and records it (run_short.sh has already marked the sha as done), then stops
# ORW-879: a run drives a headless browser, and on a loaded shared box that made every local test slower (11-24: load 15 to 18 on 8 cores, one run sat 36 minutes). While the 1-minute load average is over the cap
# (default 12, the shared box's agreed ceiling; LOAD_CAP overrides, LOADAVG_FILE and CORES are for tests) a poll DEFERS: run_short.sh is not called, so the sha is not marked done and the next poll tries it again. The deferral is
# printed and appended to a log of its own (never to the verdict log, which the board watch reads as one verdict line per run).
load_deferred() {
  local file=${LOADAVG_FILE:-/proc/loadavg} cores=${CORES:-$(nproc 2>/dev/null || echo 1)} cap load
  cap=${LOAD_CAP:-12}; load=$(cut -d' ' -f1 "$file" 2>/dev/null) || return 1
  [ -n "$load" ] || return 1
  awk -v l="$load" -v c="$cap" 'BEGIN { exit !(l > c) }' || return 1
  echo "$(date -u +%FT%TZ) DEFERRED load=$load cap=$cap (cores=$cores): the next poll tries again" | tee -a "$STATE/watch-deferred$RIG_SUFFIX.log"
}
# ORW-109: the run budget. RUNS holds one line per run started ("<local date> <epoch> <verdict>"); TODAY / NOW are for tests (the machine's local date is the day).
RUNS="$STATE/watch-runs$RIG_SUFFIX.log"
budget_deferred() {
  local today=${TODAY:-$(date +%F)} now=${NOW:-$(date +%s)} max=${MAX_RUNS_PER_DAY:-4} gap=${MIN_GAP_MINUTES:-180} n last why=""
  n=$(awk -v d="$today" '$1 == d' "$RUNS" 2>/dev/null | wc -l)
  last=$(tail -n 1 "$RUNS" 2>/dev/null | awk '{print $2}')
  if [ "$n" -ge "$max" ]; then why="daily cap: $n of $max runs on $today"
  elif [ -n "$last" ] && [ $(( now - last )) -lt $(( gap * 60 )) ]; then why="gap: the last run started $(( (now - last) / 60 )) min ago (minimum $gap)"; fi
  [ -n "$why" ] || return 1
  echo "$(date -u +%FT%TZ) SKIPPED-BUDGET $why: the newest main is tested at the next allowed poll" | tee -a "$STATE/watch-deferred$RIG_SUFFIX.log"
}
poll() {
  local out line rc child started
  load_deferred && return 0
  budget_deferred && return 0
  started=${NOW:-$(date +%s)}; out=$(mktemp); "$HERE/run_short.sh" --if-new main > "$out" 2>&1 & child=$!
  while :; do wait "$child"; rc=$?; kill -0 "$child" 2>/dev/null || break; done   # a trapped signal interrupts `wait` while the child still runs: wait again
  line=$(tail -1 "$out"); rm -f "$out"
  case "$line" in *SKIPPED*|*BUSY*) return 0;; esac   # nothing new, or the slot is in use: try again next poll
  echo "${TODAY:-$(date +%F)} $started ${line%% /*}" >> "$RUNS"   # counted against the budget: a run was started (COULD-NOT-RUN included: it staged a build)
  echo "$(date -u +%FT%TZ) $line" >> "$LOG"; echo "$line"
  return $rc
}
if [ "${1:-}" = "--once" ]; then poll; exit $?; fi
# The period is measured from the START of each poll, so a long run does not push the next fetch out by its whole length. This watcher tests the NEWEST main tip
# each time (ORW-109: a cheap latest-tip check); commits superseded while a run was active are covered by the tip that contains them, and a FAIL is bisected by hand.
while [ "$STOP" = 0 ]; do
  t0=$(date +%s); poll || true
  [ "$STOP" = 0 ] || break
  left=$(( POLL - ($(date +%s) - t0) )); [ "$left" -gt 0 ] && { sleep "$left" & wait $!; }
done

#!/usr/bin/env bash
# The L3 practice season: ONE command from the staged rig to ONE report. Same rig rules as season.sh (slot, lock, stop by PID); the read is l3_read.py.
#   L3_CARDS=<run sheet file> scripts/live-run/l3_season.sh [--read-only RUN_DIR]
# Needs the dev model wired in the rig's secrets exactly as season.sh does. Play only: it edits no code and prints no key.
# --read-only RUN_DIR skips staging and playing and only re-reads a finished run (the ledger, timing file and model-call archive in that run's front-end data).
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); KIT=${ORWELL_KIT:-$HERE/../rehearsal-kit}
read_run() {  # RUN_DIR FE_DATA [LLM_IO]
  local out="$1/l3"; mkdir -p "$out"
  python3 "$HERE/l3_read.py" --fe-data "$2" --llm-io "${3:-$2/llm-io.jsonl}" ${L3_WHAT_FIRED:+--what-fired "$L3_WHAT_FIRED"} ${L3_CARDS:+--cards "$L3_CARDS"} --out "$out"
}
if [ "${1:-}" = "--stub" ]; then   # ORW-1674: the whole chain on a local stack with a fake narrator: boot, play N turns with live_full.py over the real front end, read, stop. No model, no spend.
  ST=${2:?stack dir}; TURNS=${L3_STUB_TURNS:-120}; ROOT=$(cd "$HERE/../.." && pwd)
  bash "$HERE/l3_stub_stack.sh" up "$ST" || exit 2
  PYV="$ROOT/frontend/.venv/bin/python3"; [ -x "$PYV" ] || PYV=python3
  "$PYV" "$HERE/live_full.py" --creds "$ST/creds.json" --max-spend 5 --max-turns "$TURNS" --out "$ST/play" > "$ST/play.out" 2>&1; RC=$?
  read_run "$ST" "$ROOT/frontend/data" "$ST/fe/llm-io.jsonl"; RR=$?
  bash "$HERE/l3_stub_stack.sh" down "$ST" >/dev/null
  echo "L3 STUB play=$RC read=$RR $ST/l3/l3-report.md"; exit 0   # the stub narrates nothing real, so its verdicts are about the chain, never about the game
fi
if [ "${1:-}" = "--read-only" ]; then
  RUN=${2:?run dir}; read_run "$RUN" "${L3_FE_DATA:-$RUN/frontend-data}"; exit $?
fi
. "$KIT/slot.sh"
STATE=$RIG_STATE_DIR; mkdir -p "$STATE"
exec 9>"$RIG_LOCK"; flock -n 9 || { echo "L3 BUSY (rig slot $RIG_SLOT)"; exit 3; }
PY=""
cleanup() { [ -n "$PY" ] && { kill "$PY" 2>/dev/null; wait "$PY" 2>/dev/null; }; "$KIT/stop.sh" >/dev/null 2>&1; }
trap cleanup EXIT; trap 'exit 143' TERM; trap 'exit 130' INT
git -C "$RIG_HOME/orwell" fetch -q origin main; SHA=$(git -C "$RIG_HOME/orwell" rev-parse --short=8 origin/main)
"$KIT/stage2.sh" > "$STATE/stage$RIG_SUFFIX.log" 2>&1 || { echo "L3 COULD-NOT-RUN $SHA stage failed"; exit 2; }
RUN=$(cat $RIG_RUN_PTR)
# the dev season runs on the dev defaults: shadow extractors and the shadowed judge on, images off (a non-production data dir turns the shadows on by itself)
python3 - "$WT/frontend/data/settings.json" <<'P' || { echo "L3 COULD-NOT-RUN $SHA could not switch images off"; exit 2; }
import json, sys
f = sys.argv[1]; d = json.load(open(f)); d["image_gen_enabled"] = False; json.dump(d, open(f, "w"))
P
export TMPDIR=${TMPDIR:-$RIG_HOME/.cache/a9chrome-tmp}; mkdir -p "$TMPDIR"
"$RIG_HOME/orwell/frontend/.venv/bin/python3" "$HERE/live_week.py" --season --fe "$RIG_BASE" --engine "$RIG_ENGINE_URL" --run-dir "$RUN" > "$RUN/live_season.out" 2>&1 & PY=$!
wait "$PY"; RC=$?; PY=""
read_run "$RUN" "$WT/frontend/data"; RR=$?
"$KIT/stop.sh" >/dev/null 2>&1
echo "L3 SEASON play=$RC read=$RR $SHA $RUN/l3/l3-report.md"; [ $RC -le 1 ] && exit $RR || exit 2

#!/usr/bin/env bash
# The L3 practice season: ONE command from the staged rig to ONE report. Same rig rules as season.sh (slot, lock, stop by PID); the read is l3_read.py.
#   L3_CARDS=<run sheet file> scripts/live-run/l3_season.sh [--read-only RUN_DIR]
# Needs the dev model wired in the rig's secrets exactly as season.sh does. Play only: it edits no code and prints no key.
# L3_EVICTION_LEG=1 (ORW-796, OFF by default) plays the player abrasively and keeps going past their eviction; the read then counts the exit-interview / spectator-choice cards and checks for a double advance. It tries, it does not steer: no engine back door.
# The ORW-795 alliance probe always runs (a spoken yes to a live pitch, else a spoken named-group proposal) and the read prints its one line.
# --read-only RUN_DIR skips staging and playing and only re-reads a finished run (the ledger, timing file and model-call archive in that run's front-end data).
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); KIT=${ORWELL_KIT:-$HERE/../rehearsal-kit}
read_run() {  # RUN_DIR FE_DATA
  local out="$1/l3"; mkdir -p "$out"
  python3 "$HERE/l3_read.py" --fe-data "$2" --llm-io "$2/llm-io.jsonl" $([ -f "$1/fe.log" ] && echo --fe-log "$1/fe.log") ${L3_WHAT_FIRED:+--what-fired "$L3_WHAT_FIRED"} ${L3_CARDS:+--cards "$L3_CARDS"} $([ -f "$1/turns.jsonl" ] && echo --turns "$1/turns.jsonl") ${L3_EVICTION_LEG:+--eviction-leg} --out "$out"
}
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
export L3_SETTINGS_START="$RUN/gate-settings-start.json"
# the dev season runs on the dev defaults: shadow extractors and the shadowed judge on, images off (a non-production data dir turns the shadows on by itself)
python3 - "$WT/frontend/data/settings.json" <<'P' || { echo "L3 COULD-NOT-RUN $SHA could not switch images off"; exit 2; }
import json, os, sys
f = sys.argv[1]; d = json.load(open(f)); d["image_gen_enabled"] = False
d.update(json.loads(os.environ.get("L3_SETTINGS") or "{}"))  # gate_runs.py (ORW-1248): non-secret dev dials only, e.g. overseer_mode shadow
json.dump(d, open(f, "w"))
if os.environ.get("L3_SETTINGS_START"):  # gate_runs.py: the dials as written, kept in the run dir for the start-of-season read (no secrets: two keys)
    json.dump({k: d.get(k) for k in ("overseer_mode", "game_shadow_extractors")}, open(os.environ["L3_SETTINGS_START"], "w"))
P
export TMPDIR=${TMPDIR:-$RIG_HOME/.cache/a9chrome-tmp}; mkdir -p "$TMPDIR"
"$RIG_HOME/orwell/frontend/.venv/bin/python3" "$HERE/live_week.py" --season ${L3_EVICTION_LEG:+--eviction-leg} --fe "$RIG_BASE" --engine "$RIG_ENGINE_URL" --run-dir "$RUN" > "$RUN/live_season.out" 2>&1 & PY=$!
wait "$PY"; RC=$?; PY=""
read_run "$RUN" "$WT/frontend/data"; RR=$?
"$KIT/stop.sh" >/dev/null 2>&1
echo "L3 SEASON play=$RC read=$RR $SHA $RUN/l3/l3-report.md"; [ $RC -le 1 ] && exit $RR || exit 2

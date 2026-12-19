# ORW-109: the small pure helpers of run_short.sh (sourced by it; unit-tested in frontend/tests/test_live_run_tooling.py).

# A spend cap must be a finite positive decimal ("0.5", "3"): anything else makes the guard exit or never trip while the driver runs uncapped.
short_valid_cap() { [[ "$1" =~ ^([0-9]+\.?[0-9]*|\.[0-9]+)$ ]] && awk -v c="$1" 'BEGIN { exit !(c + 0 > 0 && c + 0 < 1e9) }'; }

# The report's "- Spend:" line reads spend.json, which the final recount rewrites AFTER the driver wrote report.md: bring the line up to date.
# $1 run dir
short_patch_spend() {
  local run="$1"
  [ -f "$run/report.md" ] && [ -f "$run/spend.json" ] || return 0
  python3 - "$run" <<'P'
import json, re, sys
run = sys.argv[1]
try: usd = json.load(open(f"{run}/spend.json")).get("usd_estimate")
except Exception: sys.exit(0)
if usd is None: sys.exit(0)
rp = f"{run}/report.md"; t = open(rp).read()
t = re.sub(r"^- Spend: \$[^ ]+ of", f"- Spend: ${usd} of", t, count=1, flags=re.M)
open(rp, "w").write(t)
P
}

# The spend guard stops the driver BEFORE it writes its report: leave a report that says so, instead of a path to nothing.
# $1 run dir  $2 sha  $3 cap
short_partial_report() {
  local run="$1" sha="$2" cap="$3"
  if [ -f "$run/report.md" ]; then
    # The driver finished and scored before the final recount found the cap passed: keep its checks, but the title says CAPPED like the wrapper's verdict (review of #2795).
    grep -q '^# Live run (short tier) - CAPPED' "$run/report.md" || sed -i "1s/^# Live run (short tier) - .*/# Live run (short tier) - CAPPED (the spend went over the \\\$$cap cap after the checks below were scored; they are kept for reading, the run counts as CAPPED)/" "$run/report.md"
    return 0
  fi
  {
    echo "# Live run (short tier) - CAPPED"; echo
    echo "- Build: \`$sha\`; the spend cap of \$$cap was hit and the guard stopped the run before the driver wrote its report: NO checks were scored."
    echo "- Spend: \$$(python3 -c "import json,sys; print(json.load(open('$run/spend.json')).get('usd_estimate','?'))" 2>/dev/null || echo '?') of a \$$cap cap"; echo
    echo "## Driver output (tail)"; echo; tail -n 30 "$run/live_short.out" 2>/dev/null | sed 's/^/    /'
  } > "$run/report.md"
}

# ORW-109: the board comment's header. The driver writes bar-report.md / plane-comment.html BEFORE the final spend recount and without the day's total, so bring
# them up to date: this run's final spend, the model, the per-run cap, and the DAILY TOTAL spent on this rig (every run directory of either slot staged on the
# machine's local date, the same date stage2.sh stamps into the directory name). Only numbers, the sha and the model id are written: no transcript, no names.
# $1 run dir  $2 sha  $3 cap  [$4 playtest dir, default the run dir's parent]  [$5 day as YYYYMMDD, default today]
short_daily_header() {
  local run="$1"
  [ -f "$run/plane-comment.html" ] || return 0
  python3 - "$run" "$2" "$3" "${4:-$(dirname "$run")}" "${5:-$(date +%Y%m%d)}" <<'P'
import glob, html, json, os, re, sys
run, sha, cap, top, day = sys.argv[1:6]
def usd(d):
    try: return float(json.load(open(os.path.join(d, "spend.json"))).get("usd_estimate") or 0)
    except Exception: return 0.0
dirs = sorted({d for p in ("rehearsal-", "slot2-rehearsal-") for d in glob.glob(os.path.join(top, f"{p}{day}-*")) if os.path.isdir(d)})
total = round(sum(usd(d) for d in dirs), 4); mine = round(usd(run), 4)
try: model = json.load(open(os.path.join(run, "meta.json"))).get("model") or "?"
except Exception: model = "?"
day_s = f"{day[:4]}-{day[4:6]}-{day[6:]}"
line = f"build {sha}, model {model}, per-run spend cap ${cap}, this run's spend ${mine}, daily total on the rig ${total} ({len(dirs)} runs on {day_s}, machine local date)"
pc = os.path.join(run, "plane-comment.html"); t = open(pc).read()
t = re.sub(r"spend \$[^ ]+ of \$", f"spend ${mine} of $", t, count=1)
if "daily total on the rig" not in t: t = f"<p><strong>Run header:</strong> {html.escape(line)}</p>" + t
open(pc, "w").write(t)
md = os.path.join(run, "bar-report.md")
if os.path.exists(md):
    m = open(md).read()
    m = re.sub(r"^- Spend: \$[^ ]+ of", f"- Spend: ${mine} of", m, count=1, flags=re.M)
    if "daily total on the rig" not in m: m = re.sub(r"^(# .*\n\n)", lambda g: g.group(1) + f"- Header: {line}\n", m, count=1)
    open(md, "w").write(m)
js = os.path.join(run, "bar-report.json")
try:
    d = json.load(open(js)); d["header"] = {"sha": sha, "model": model, "cap_usd": cap, "run_usd": mine, "daily_total_usd": total, "daily_runs": len(dirs), "day": day_s}
    json.dump(d, open(js, "w"), indent=1)
except Exception: pass
P
}

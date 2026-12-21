#!/usr/bin/env bash
#
# orwell — update. Pulls, rebuilds the engine, refreshes front-end deps, and restarts services.
# It NEVER touches <app>/data, so the save (state + souls) is preserved (ties to #7).
#
# Run it EITHER on the Proxmox host (it locates the orwell LXC and updates INSIDE it) OR directly
# inside the container. On the host it mirrors deploy/orwell.sh's pct bridge; the app and its git
# checkout live in the LXC, never on the host (where there is no git / no app dir).
#
# Legacy-aware: a container provisioned BEFORE the bbai -> orwell rename (app in /opt/bbai with
# bbai-* services) is updated in place — the engine and front-end still honor the deprecated BBAI_*
# env, so its existing data/.env keeps working untouched.
set -euo pipefail

# ORW-229 / ORW-1597: a fingerprint of HOW this updater installs (its install recipe), taken before the fetch below
# replaces the file on disk. It is part of the install record, so a change to an install step (a command, a flag, the
# install environment) forces one full reinstall, and any other edit of this script does not (ORW-1597: hashing the
# whole file made every edit cost every box a full npm ci + pip install + /play build). The recipe is every line
# between an ">>> install-recipe" and a "<<< install-recipe" marker comment, without comments, blank lines, echo lines
# or indentation; frontend/tests/test_orw1597_install_recipe_fp.py fails when an install command sits outside one.
# Unreadable (e.g. run as `bash -c "..."`) or broken markers => a value that never matches, i.e. always the full install.
install_recipe_fp() {
  local recipe
  [[ -r "${1:-}" ]] || return 0
  recipe="$(awk '
    /^[[:space:]]*# >>> install-recipe/ { if (on) bad = 1; on = 1; next }
    /^[[:space:]]*# <<< install-recipe/ { if (!on) bad = 1; on = 0; next }
    on {
      l = $0; sub(/^[[:space:]]+/, "", l); sub(/[[:space:]]+$/, "", l)
      if (l == "" || l ~ /^#/ || l ~ /^echo[[:space:]]/) next
      buf = buf l "\n"; n++
    }
    END { if (on || bad || !n) exit 1; printf "%s", buf }' "$1" 2>/dev/null)" || return 0
  printf '%s\n' "$recipe" | { sha256sum || shasum -a 256; } 2>/dev/null | cut -d' ' -f1 || true
}
__INSTALL_RECIPE_FP="$(install_recipe_fp "${BASH_SOURCE[0]:-}")"
[[ -n "$__INSTALL_RECIPE_FP" ]] || __INSTALL_RECIPE_FP="unknown-$$-${RANDOM}"

APP_DIR_EXPLICIT="${APP_DIR:-}"     # honor an explicit override; otherwise auto-detect below
BRANCH="${BRANCH:-main}"
# B71/ops A4 — pin + rollback:
#   REF=<sha|tag>          update to a PINNED ref (a tag, a full SHA, or an abbreviated SHA) instead of
#                          the branch tip
#   orwell-update.sh --rollback   return to the previous build (SHA + dist) recorded by the last update
#
# A failed update leaves a RUNNABLE app: on ANY failure once the update has begun (fetch, npm, pip, env
# reconcile, unit reconcile) the previous SHA, its engine + front-end dependencies and its dist are
# restored, and the restored build is verified to start BEFORE "reverted" is printed or recorded. If the
# revert itself fails the script says so plainly. Exit codes: 0 ok · 1 failed, previous build in place
# (restored + verified, or never touched) · 3 failed AND the revert failed (the box may not start) ·
# 75 another update already holds the lock.
# The rollback pair (data/.update-prev + dist.prev) moves together, only when an update fully succeeds.
# One shared flock (/run/orwell-update.lock) keeps the web Update, Update+Reset and a manual run from
# working in the same tree at once.
# A4/ruling #17 — private-repo token (one-time setup / annual rotation for an EXISTING install):
#   orwell-update.sh --set-token  prompt for (or take GIT_TOKEN=) the deploy PAT, persist it into
#                                 data/.env, and wire the git credential helper — then exit.
#   orwell-update.sh --no-restart do the full update but SKIP the final `systemctl restart` — used
#                                 by the composed Update + Reset tier (orwell-update-reset.sh) so the
#                                 OOBE reset that follows owns the single final restart.
REF="${REF:-}"
# ORW-1459 — CI gate: the default (no REF) update deploys the newest commit on BRANCH whose `ci-gate` check is GREEN, never the bare
# branch tip. A tip that is running, failed, cancelled or whose state cannot be read is not deployed; the script says which commit and
# which state, and falls back to the newest green commit among the last ORWELL_CI_GATE_DEPTH (default 15). An unknown state is never
# green. A deliberate override: `--skip-ci-gate` or ORWELL_UPDATE_SKIP_CI_GATE=1 (operator at the box; logged). REF=<sha|tag> pins as before.
SKIP_CI_GATE=0; [[ "${ORWELL_UPDATE_SKIP_CI_GATE:-}" == "1" ]] && SKIP_CI_GATE=1
CI_GATE_PICKED=""; UPDATE_REFUSED=""
ROLLBACK=0; SET_TOKEN=0; NO_RESTART=0
# ORW-1475 (Kevin 12-04: "once the game has begun there is plenty of down time ... to do the update quickly"): --gap (or ORWELL_UPDATE_GAP=1) is the GAP update. No "quiet for N minutes"
# wait. In a running game the swap goes between turns at once (hold new turns, wait for the one in flight, restart, warm, release). A cast being written right now is the one thing
# that defers it, and it is never cut or restarted: the update waits for the cast to finish. Unlike --force it is honored from an automated caller (it never cuts a turn or a cast).
GAP=0; [[ "${ORWELL_UPDATE_GAP:-}" == "1" ]] && GAP=1
# ORW-1475: on a box whose units run the slot process (deploy/orwell-inplace.sh) an update starts the new engine + front end beside the running ones and moves the game over
# between turns, with no restart and no idle wait. Any failure falls back to the gap update (a restart between turns). `--restart` (or ORWELL_UPDATE_RESTART=1) restarts on
# purpose. Staged rollout (deploy/orwell-inplace.sh): ORWELL_UPDATE_INPLACE decides when set; unset it is on for development machines only. An update never writes it.
RESTART_ONLY=0; [[ "${ORWELL_UPDATE_RESTART:-}" == "1" ]] && RESTART_ONLY=1
# ORW-206 — live-game guard: before the build/restart the updater DEFERS while a player has chatted in the
# last ORWELL_UPDATE_IDLE_MINUTES (default 30), polling until idle, then runs by itself. ORW-1074: it NEVER gives up and
# restarts a live game; after ORWELL_UPDATE_MAX_DEFER_MINUTES (default 240) it only ALERTS and keeps waiting. `--force` (or
# ORWELL_UPDATE_FORCE=1) skips the check ONLY when a human runs it at a terminal (stdin a tty, e.g. `ssh -t`); from a
# script, cron or an ssh without a tty it is downgraded to a normal deferring run (see update_force_honored).
# ORW-406: "force" means "do not wait for the player to go idle", NOT "cut a turn": a forced run (and the web-side
# force request) still waits, bounded by ORWELL_UPDATE_TURN_WAIT_SECONDS (default 120, max 300), for no player turn
# to be in flight before it restarts. Emergencies only: `--force-now` (or ORWELL_UPDATE_FORCE_NOW=1) also skips that
# turn wait and may cut a turn mid-reply. The mode used (normal|force|force-now) is logged on the invocation line.
# Status: /run/orwell/update-deferred (root-owned; also the web Update page via update-status.json; also shown by `orwell-doctor.sh --status`). See deploy/orwell-live-game.sh.
FORCE=0; [[ "${ORWELL_UPDATE_FORCE:-}" == "1" ]] && FORCE=1
FORCE_NOW=0; [[ "${ORWELL_UPDATE_FORCE_NOW:-}" == "1" ]] && { FORCE_NOW=1; FORCE=1; }
# --no-restart: do the full update (pull → rebuild → refresh deps → reconcile units) but SKIP the
# final `systemctl restart`. Added for the composed Update + Reset tier (orwell-update-reset.sh),
# which runs the update with restart suppressed and lets the OOBE reset perform the SINGLE final
# restart. Additive guard only — it never changes what the update builds. Accepted in any position.
for __a in "$@"; do
  case "$__a" in
    --rollback)   ROLLBACK=1 ;;
    --set-token)  SET_TOKEN=1 ;;
    --no-restart) NO_RESTART=1 ;;
    --gap)        GAP=1 ;;
    --restart)    RESTART_ONLY=1 ;;
    --force)      FORCE=1 ;;
    --ignore-hold) export ORWELL_UPDATE_IGNORE_HOLD=1 ;;
    --force-now)  FORCE=1; FORCE_NOW=1 ;;
    --skip-ci-gate) SKIP_CI_GATE=1 ;;
  esac
done
CT_HOSTNAME_SET="${CT_HOSTNAME:+1}"   # explicit override disables the legacy-name fallback
CT_HOSTNAME="${CT_HOSTNAME:-orwell}"

# ── Optional whiptail TUI (deploy/orwell-tui.sh) ───────────────────────────────────────────────
# Used for the action menu + token entry when run on a TTY with whiptail present. Absent (e.g.
# the /tmp copy this script pushes into the container, which runs over pct exec with no PTY) →
# tui_active is false and the plain-text prompts below run unchanged. The lib is searched beside
# this file first, then the installed checkout, so even the pushed copy finds it.
__here="$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd || true)"
# ORW-484: this script runs as root, and the host bridge pushes it to /tmp (world-writable) in the container, so
# "beside this file" is /tmp there. A library is sourced from beside this file ONLY when the file and its directory are
# regular, non-symlink, owned by root (or by whoever runs this) and not other-writable (and, as root, not group-writable); /tmp (mode 1777) never
# qualifies, so a file a local user plants at /tmp/orwell-live-game.sh is never sourced as root. The installed
# checkout copies (a root-owned code tree) are the fallback and the normal source for the pushed copy.
__lib_trusted() {
  local f="$1" p m o
  [[ -f "$f" && ! -L "$f" && -r "$f" ]] || return 1
  for p in "$f" "$(dirname "$f")"; do
    o="$(stat -c %u "$p" 2>/dev/null)" || return 1
    [[ "$o" == "0" || "$o" == "$(id -u)" ]] || return 1
    m="$(stat -c %a "$p" 2>/dev/null)" || return 1
    (( (8#$m & 8#002) == 0 )) || return 1                                 # never writable by everyone (so never /tmp)
    [[ "$(id -u)" != "0" ]] || (( (8#$m & 8#020) == 0 )) || return 1      # as root: nor by a group
  done
}
__source_lib() {
  local name="$1" d
  for d in "$__here" /opt/orwell/deploy /opt/bbai/deploy; do
    [[ -n "$d" ]] || continue
    if [[ "$d" == "$__here" ]]; then __lib_trusted "${d}/${name}" || continue
    else [[ -r "${d}/${name}" ]] || continue; fi
    . "${d}/${name}"; return 0
  done
  return 1
}
__source_lib orwell-tui.sh || true
type tui_active >/dev/null 2>&1 || tui_active() { return 1; }

# ── live-game guard lib (ORW-206). Missing ⇒ the check is simply skipped (fail open: an update must never
# be blocked by its own guard). Searched like the libs above, so the pushed /tmp copy finds it too.
__source_lib orwell-live-game.sh || true
__source_lib orwell-deploy-hold.sh || true   # ORW-1145: the dev live-check deploy hold (data/.deploy-hold)
__source_lib orwell-inplace.sh || true       # ORW-1475: update in place (absent => every update restarts, as before)

# ORW-1475: the build is the update's only long, heavy part (npm ci, the esbuild and vite builds, pip, the model prefetch), and it runs on the SAME box as the build that is still serving.
# On 2026-12-18 two updates took the production host to a load of about 44-50 on 8 cores and about 46% IO pressure for one to two minutes: the page hung for more than 10 s while the old
# build was supposed to be answering. So every heavy build step runs at the lowest CPU priority and in the IDLE IO class: the serving processes win every contest for the cores and the disk, and
# the build simply takes longer. It is only ever the build (never the hold, the switch or a rollback, which must stay quick). ORWELL_UPDATE_LOWPRIO=0 runs the build at normal priority.
lowprio() {
  [[ "${ORWELL_UPDATE_LOWPRIO:-1}" != 0 ]] || { "$@"; return; }
  local -a pre=()
  command -v nice >/dev/null 2>&1 && pre+=(nice -n 19)
  command -v ionice >/dev/null 2>&1 && pre=(ionice -c3 "${pre[@]}")
  "${pre[@]}" "$@"
}

# ORW-1074: a --force that no human typed (no terminal on stdin, not forwarded by our own bridge from one) is NOT a force.
if [[ $FORCE -eq 1 ]] && type update_force_honored >/dev/null 2>&1 \
   && [[ "$(update_force_honored 1 "$([[ -t 0 ]] && echo 1 || echo 0)" "${ORWELL_UPDATE_FORCE_FROM_TTY:-0}")" == downgraded ]]; then
  echo "==> --force ignored: no terminal on stdin (a script/bot/ssh without -t). Running as a normal update that WAITS for the game to be idle; a human who must cut a live game uses a terminal (ssh -t)."
  FORCE=0; FORCE_NOW=0
fi

# ── ops-progress lane: step-by-step progress to data/ops/<action>-status.json (sourced helper) ──
# Lets the admin health page render a live timeline for THIS update (fetching → rebuilding →
# refreshing deps → restarting → updated). Best-effort; missing helper ⇒ no-op stubs. The
# in-container run is the one that does the work, so the steps fire there (the host bridge exits).
__source_lib orwell-ops-progress.sh || true
type ops_progress_init >/dev/null 2>&1 || { ops_progress_init() { :; }; ops_progress_step() { :; }; ops_progress_done() { :; }; ops_progress_fail() { :; }; }

# Interactive front door: with no action chosen and a TTY, offer the same actions as the flags.
# Automation (flags / env / no TTY) is completely unaffected — this block is skipped entirely.
if [[ $ROLLBACK -eq 0 && $SET_TOKEN -eq 0 && -z "${REF:-}" && $# -eq 0 ]] && tui_active; then
  ORWELL_TUI_TITLE="Orwell — update"
  __act=""
  wt_menu __act "Update / maintenance for this Orwell install:" \
    tip      "Update to the latest build (branch tip)" \
    ref      "Update to a pinned commit or tag…" \
    rollback "Roll back to the previous build" \
    token    "Set / rotate the deploy token…" \
    || { echo "cancelled."; exit 0; }
  case "$__act" in
    ref)      wt_input REF "Commit SHA or tag to deploy:" "" || { echo "cancelled."; exit 0; } ;;
    rollback) ROLLBACK=1 ;;
    token)    SET_TOKEN=1 ;;
  esac
fi

# REF reaches `git fetch` (and, over the host→container bridge, a quoted shell string): accept only what a
# tag / SHA / ref name can contain and never a leading "-" (option injection).
if [[ -n "$REF" && ! "$REF" =~ ^[A-Za-z0-9_][A-Za-z0-9._/@+-]*$ ]]; then
  echo "ERROR: REF='${REF}' is not a valid tag or commit SHA." >&2
  exit 1
fi

# First install dir found here: an explicit override, then the current path, then the legacy one.
find_app() {
  local d
  for d in "${APP_DIR_EXPLICIT:-}" /opt/orwell /opt/bbai; do
    [[ -n "$d" && -d "$d/.git" ]] && { printf '%s' "$d"; return 0; }
  done
  return 1
}

# ── Host → container bridge ────────────────────────────────────────────────────────────────────
# On a Proxmox host (pct present) the app lives inside the LXC, not here — so locate the orwell
# container and re-run this update inside it, exactly as deploy/orwell.sh runs the installer.
# Inside the container pct does not exist (and the app dir does), so this block is skipped and the
# update runs directly. Override the target with CTID=<id> or CT_HOSTNAME=<name>.
if command -v pct >/dev/null 2>&1 && ! find_app >/dev/null 2>&1; then
  CTID="${CTID:-$(pct list 2>/dev/null | awk -v n="$CT_HOSTNAME" 'NR>1 && $NF==n {print $1}' || true)}"
  # Legacy-aware: a pre-rename box may still run an LXC literally named "bbai".
  [[ -n "$CTID" || -n "$CT_HOSTNAME_SET" ]] || CTID="$(pct list 2>/dev/null | awk 'NR>1 && $NF=="bbai" {print $1}' || true)"
  [[ -n "$CTID" ]] || { echo "ERROR: no orwell LXC found (hostname '${CT_HOSTNAME}' or legacy 'bbai'). Set CTID=<id> and retry." >&2; exit 1; }
  [[ "$(printf '%s' "$CTID" | wc -w)" -eq 1 ]] || { echo "ERROR: multiple containers named '${CT_HOSTNAME}' (${CTID//$'\n'/ }). Set CTID=<id>." >&2; exit 1; }
  [[ "$(pct status "$CTID" 2>/dev/null)" == *running* ]] || { echo "ERROR: LXC ${CTID} is not running — start it first: pct start ${CTID}" >&2; exit 1; }

  echo "==> orwell lives in LXC ${CTID}; updating inside the container"
  # --set-token: capture the token on the host (prompt if interactive), then forward it via a
  # pushed root-only file — never on a pct exec command line (host ps) and never in a URL.
  if [[ $SET_TOKEN -eq 1 ]]; then
    if [[ -z "${GIT_TOKEN:-}" ]]; then
      if tui_active; then
        wt_password GIT_TOKEN "Deploy token (fine-grained PAT, Contents: Read-only on the repo):" || { echo "cancelled."; exit 0; }
      elif [[ -t 0 ]]; then
        read -rs -p "Deploy token (fine-grained PAT, Contents: Read-only on the repo): " GIT_TOKEN; echo
      fi
    fi
    [[ -n "${GIT_TOKEN:-}" ]] || { echo "ERROR: --set-token needs GIT_TOKEN=<pat> (or a TTY to prompt)." >&2; exit 1; }
    # The token file must not outlive this run on ANY exit (a failed push, Ctrl-C, set -e): EXIT trap.
    TMP_TOKEN="$(mktemp /tmp/orwell-token-XXXXXX)"
    trap 'rm -f "$TMP_TOKEN"' EXIT
    trap 'exit 130' INT TERM
    chmod 600 "$TMP_TOKEN"
    printf 'GIT_TOKEN=%s\n' "$GIT_TOKEN" > "$TMP_TOKEN"
    pct push "$CTID" "$TMP_TOKEN" /tmp/orwell-token --perms 0600
    rm -f "$TMP_TOKEN"
  fi
  # LOCAL-COPY bridge (A4/ruling #17 — closes audit E84): never curl a branch tip from GitHub.
  # Run from a file → push THAT file; run via `bash -c "$(...)"` → push the running text
  # (BASH_EXECUTION_STRING); otherwise run the container's own checked-out copy (its first act
  # is `git pull`, so the staleness window is one update cycle — the E84 integrity shape).
  FWD_FLAG=""; [[ $ROLLBACK -eq 1 ]] && FWD_FLAG="--rollback"; [[ $SET_TOKEN -eq 1 ]] && FWD_FLAG="--set-token"
  [[ $NO_RESTART -eq 1 ]] && FWD_FLAG="${FWD_FLAG:+$FWD_FLAG }--no-restart"
  [[ $FORCE -eq 1 ]] && FWD_FLAG="${FWD_FLAG:+$FWD_FLAG }--force"
  [[ $FORCE_NOW -eq 1 ]] && FWD_FLAG="${FWD_FLAG:+$FWD_FLAG }--force-now"
  [[ ${GAP:-0} -eq 1 ]] && FWD_FLAG="${FWD_FLAG:+$FWD_FLAG }--gap"
  [[ ${RESTART_ONLY:-0} -eq 1 ]] && FWD_FLAG="${FWD_FLAG:+$FWD_FLAG }--restart"
  [[ "${ORWELL_UPDATE_IGNORE_HOLD:-0}" == 1 ]] && FWD_FLAG="${FWD_FLAG:+$FWD_FLAG }--ignore-hold"
  # Live-game guard tunables ride along (digits only, so nothing can inject into the quoted string).
  FWD_LG=""
  for __k in ORWELL_UPDATE_CAST_ACTIVE_SECONDS ORWELL_UPDATE_IDLE_MINUTES ORWELL_UPDATE_MAX_DEFER_MINUTES ORWELL_UPDATE_DEFER_POLL_SECONDS ORWELL_UPDATE_TURN_WAIT_SECONDS ORWELL_UPDATE_WARM_WAIT_SECONDS ORWELL_UPDATE_LOCK_WAIT; do
    [[ "${!__k:-}" =~ ^[0-9]+$ ]] || continue
    # The wait bounds are capped (24 h): a huge value would make flock fail and be reported as "another update is running".
    case "$__k" in ORWELL_UPDATE_TURN_WAIT_SECONDS|ORWELL_UPDATE_WARM_WAIT_SECONDS|ORWELL_UPDATE_LOCK_WAIT)
      __v="${!__k}"; __v="${__v#"${__v%%[!0]*}"}"; __v="${__v:-0}"   # ORW-465: leading zeros do not count against the length ("000000090" is 90)
      if (( ${#__v} > 6 )) || (( 10#$__v > 86400 )); then echo "==> ${__k}=${__v} ignored (more than 86400); the default applies"; continue; fi ;;
    esac
    case "$__k" in ORWELL_UPDATE_TURN_WAIT_SECONDS|ORWELL_UPDATE_WARM_WAIT_SECONDS|ORWELL_UPDATE_LOCK_WAIT) FWD_LG="${FWD_LG} ${__k}='${__v}'" ;; *) FWD_LG="${FWD_LG} ${__k}='${!__k}'" ;; esac
  done
  FWD_ENV="export ${APP_DIR_EXPLICIT:+APP_DIR='${APP_DIR_EXPLICIT}' }BRANCH='${BRANCH}' REF='${REF}'$([[ $SKIP_CI_GATE -eq 1 ]] && echo " ORWELL_UPDATE_SKIP_CI_GATE='1'")${FWD_LG}$([[ $FORCE -eq 1 ]] && echo " ORWELL_UPDATE_FORCE_FROM_TTY='1'");"
  if [[ -n "${BASH_SOURCE[0]:-}" && -r "${BASH_SOURCE[0]:-}" ]]; then
    TMP_UPDATE="$(mktemp /tmp/orwell-update-XXXXXX.sh)"
    cp "${BASH_SOURCE[0]}" "$TMP_UPDATE"
    pct push "$CTID" "$TMP_UPDATE" /tmp/orwell-update.sh
    rm -f "$TMP_UPDATE"
    pct exec "$CTID" -- bash -c "${FWD_ENV} bash /tmp/orwell-update.sh ${FWD_FLAG}"
  elif [[ -n "${BASH_EXECUTION_STRING:-}" ]]; then
    TMP_UPDATE="$(mktemp /tmp/orwell-update-XXXXXX.sh)"
    printf '%s\n' "$BASH_EXECUTION_STRING" > "$TMP_UPDATE"
    pct push "$CTID" "$TMP_UPDATE" /tmp/orwell-update.sh
    rm -f "$TMP_UPDATE"
    pct exec "$CTID" -- bash -c "${FWD_ENV} bash /tmp/orwell-update.sh ${FWD_FLAG}"
  else
    pct exec "$CTID" -- bash -c "${FWD_ENV} for d in \"\${APP_DIR:-}\" /opt/orwell /opt/bbai; do
        [ -n \"\$d\" ] && [ -f \"\$d/deploy/orwell-update.sh\" ] && exec bash \"\$d/deploy/orwell-update.sh\" ${FWD_FLAG}
      done; echo 'ERROR: no in-container deploy/orwell-update.sh found' >&2; exit 1"
  fi
  exit 0
fi

# ── In-container (or direct) update ────────────────────────────────────────────────────────────
APP_DIR="$(find_app || true)"; APP_DIR="${APP_DIR:-/opt/orwell}"

# ORW-229: onnxruntime-node's postinstall downloads its GPU (CUDA / TensorRT) execution providers from nuget on
# every `npm ci` (about 45 s of a 55 s install on the dev box). The engine never loads them: fastembed runs
# onnxruntime on the CPU, and the CPU runtime ships inside the npm package. So every npm ci / npm install this
# script runs (build, build-tools restore, revert, rollback) skips that download; an operator's explicit value
# still wins. Proven on the dev box: after a clean `npm ci` with the skip the engine boots with fastembed and
# `orwell-doctor.sh --status` reports `embeddings: provider=fastembed, degraded=false`. (Same in orwell-install.sh.)
# >>> install-recipe (ORW-1597: part of the install record — see install_recipe_fp)
export ONNXRUNTIME_NODE_INSTALL="${ONNXRUNTIME_NODE_INSTALL:-skip}"
# <<< install-recipe

# ── ORW-206: don't restart the app in the middle of a live game. Runs BEFORE the update lock on purpose:
# a deferred run holds nothing, so `--force`, --rollback and a manual run are never blocked behind it.
# Only a plain update is guarded: --rollback / --set-token are operator actions, and --no-restart is the
# composed Update + Reset tier (an explicit wipe whose reset owns the restart).
# The web Update page polls data/ops/update-status.json: tell it we are DEFERRED (not hung), via the same
# safe ops-progress writer the update itself uses.
update_defer_notify() {
  if [[ -z "${__UD_PROGRESS:-}" ]]; then
    __UD_PROGRESS=1; export ORWELL_OPS_DIR="${APP_DIR%/}/data/ops"; ops_progress_init "update" 5
  fi
  ops_progress_step 0 "$1"
}
update_defer_cancelled() {
  if [[ -n "${__UD_PROGRESS:-}" ]]; then
    if declare -F ops_progress_cancel >/dev/null; then ops_progress_cancel "update deferral was cancelled before it started; nothing was changed"
    else ops_progress_fail "update deferral was cancelled before it started"; fi
  fi
  RUN_RESULT=cancelled; RUN_DEFER_S=$(( $(date +%s) - RUN_T0 )); ops_run_record 0
  return 0
}
# ORW-398: who/how this run started, in the ops update log (a deferred run is otherwise anonymous there).
# Flags only: tokens travel in the environment, never argv.
ops_log_invocation() {
  local log="${APP_DIR%/}/data/ops-update.log"
  { printf '== orwell-update.sh invoked %s: user=%s uid=%s ssh=%s argv=[%s] force=%s mode=%s rollback=%s set-token=%s no-restart=%s ref=%s pid=%s ==\n' \
      "$(date -Is)" "$(id -un 2>/dev/null || echo '?')" "$(id -u)" "${SSH_CONNECTION:-none}" "$*" \
      "$FORCE" "$([[ $FORCE_NOW -eq 1 ]] && echo force-now || { [[ $FORCE -eq 1 ]] && echo force || echo normal; })" "$ROLLBACK" "$SET_TOKEN" "$NO_RESTART" "${REF:-none}" "$$"
  } >> "$log" 2>/dev/null || true
}
# ORW-1048: every run (any entry point: web trigger, ssh, pinned ref) leaves ONE complete, timestamped record in ops-update.log:
# ref from and to, result, deferral and revert. Written by the EXIT trap, so a run killed mid-way still records itself.
# The run's own output is also copied into the log when it is not already going there (a run started by hand over ssh).
RUN_T0="$(date +%s)"; RUN_RESULT=""; RUN_REVERT="none"; RUN_DEFER_S=0; RUN_RECORDED=0
RUN_FROM="$(git -C "${APP_DIR}" rev-parse --short=12 HEAD 2>/dev/null || echo unknown)"
ops_run_tee_output() {
  local log="${APP_DIR%/}/data/ops-update.log"
  [[ -e "$log" ]] || return 0
  [[ /proc/self/fd/1 -ef "$log" || /proc/self/fd/2 -ef "$log" ]] && return 0
  command -v tee >/dev/null 2>&1 || return 0
  exec > >(tee -a -p "$log") 2> >(tee -a -p "$log" >&2) || true   # stdout and stderr stay separate streams
}
ops_run_record() {
  [[ "$RUN_RECORDED" -eq 0 ]] || return 0
  RUN_RECORDED=1
  local rc="${1:-0}" log="${APP_DIR%/}/data/ops-update.log" res="$RUN_RESULT" to deferral=none
  [[ -n "$res" ]] || { [[ "$rc" -eq 0 ]] && res=ok || res=failed; }
  to="$(git -C "${APP_DIR}" rev-parse --short=12 HEAD 2>/dev/null || echo unknown)"
  if [[ "${UPDATE_WAIT_OVERDUE:-0}" == 1 ]]; then deferral=overdue-waited
  elif [[ "${UPDATE_WAIT_DEFERRED:-0}" == 1 || "$RUN_DEFER_S" -gt 0 ]]; then deferral=waited; fi
  [[ "$res" == cancelled ]] && deferral=cancelled
  { printf '== orwell-update.sh run record %s: result=%s exit=%s from=%s to=%s requested_ref=%s deferral=%s deferred_seconds=%s revert=%s duration_seconds=%s pid=%s ==\n' \
      "$(date -Is)" "$res" "$rc" "$RUN_FROM" "$to" "${REF:-branch-tip}" "$deferral" "$RUN_DEFER_S" "$RUN_REVERT" "$(( $(date +%s) - RUN_T0 ))" "$$"
  } >> "$log" 2>/dev/null || true
}
ops_run_record_exit() { local rc=$?; ops_run_record "$rc"; exit "$rc"; }
# The helper sourced above may be the OLDER installed copy (a host-pushed first update): give the newer helpers a safe stand-in.
declare -F update_fe_db_path >/dev/null || update_fe_db_path() { printf '%s' "$3"; }
declare -F _update_abs_path >/dev/null || _update_abs_path() { local p="$1"; [[ -n "$p" && "$p" != /* ]] && p="$(pwd)/${p#./}"; printf '%s' "$p"; }
ops_log_invocation "$@"
ops_run_tee_output
trap ops_run_record_exit EXIT
__UD_WAITED=0; __UD_SUPERSEDED=0
# ORW-1145: a dev live check holds the deploy (data/.deploy-hold, bounded: see deploy/orwell-deploy-hold.sh). A held run changes nothing and exits 0.
if [[ $ROLLBACK -eq 0 && $SET_TOKEN -eq 0 && "${ORWELL_UPDATE_IGNORE_HOLD:-0}" != 1 ]] && type update_deploy_hold_active >/dev/null 2>&1; then
  if __hold_until="$(update_deploy_hold_active "${APP_DIR}/data/.deploy-hold")"; then
    echo "==> deploy HELD until ${__hold_until} (a live check holds this box: data/.deploy-hold). Nothing was changed; the next update after the hold ends deploys the tip. Skip the hold: bash orwell-update.sh --ignore-hold"
    exit 0
  fi
fi
# ORW-1475: where the update can switch with the game up there is nothing to wait for but a cast: the gap rules apply (and are what a failed switch falls back to).
if [[ $ROLLBACK -eq 0 && $SET_TOKEN -eq 0 && $NO_RESTART -eq 0 && $RESTART_ONLY -eq 0 && $FORCE_NOW -eq 0 ]] \
   && type orwell_inplace_ready >/dev/null 2>&1 && orwell_inplace_ready "$APP_DIR"; then
  GAP=1
fi
if [[ $ROLLBACK -eq 0 && $SET_TOKEN -eq 0 && $NO_RESTART -eq 0 ]] && type update_wait_for_idle_game >/dev/null 2>&1; then
  __ud_rc=0; __ud_superseded=0
  update_wait_for_idle_game "$(update_fe_db_path "$APP_DIR" "${APP_DIR}/data/.env" "${ORWELL_FE_DATA_DIR:-${APP_DIR}/frontend/data}/app.db")" "${APP_DIR%/}/data/ops" "$FORCE" "${APP_DIR}/data/.env" || __ud_rc=$?
  if [[ $__ud_rc -eq 10 ]]; then
    # ORW-398/406: a later run went ahead. It may have FAILED and reverted, so do not assume it did this update:
    # the under-lock check below exits only if HEAD is at the requested ref AND the services were restarted on it.
    echo "==> a later update run went ahead; checking under the lock that it finished this update"
    __ud_rc=0; __ud_superseded=1; __UD_SUPERSEDED=1
  fi
  trap ops_run_record_exit EXIT   # the wait cleared its own EXIT trap; the run record must still be written
  [[ "${UPDATE_WAIT_DEFERRED:-0}" == 1 ]] && RUN_DEFER_S=$(( $(date +%s) - RUN_T0 ))
  [[ $__ud_rc -eq 0 ]] || exit "$__ud_rc"
  # ORW-488: a --rollback that ran while this update was deferred is an operator decision to leave the tip it rejected: a waiter that
  # wakes up must not fetch and redeploy that tip (the under-lock "already at the ref" check would fail, HEAD being the rolled-back commit).
  if [[ $__ud_superseded -eq 1 ]] && type update_superseded_by_rollback >/dev/null 2>&1 && update_superseded_by_rollback; then
    echo "==> a --rollback ran after this update was deferred; not redeploying the tip it rejected. Run the update again to deploy."
    exit 0
  fi
  # A run that actually waited (or was superseded) must not redo work another run finished (checked after the lock, below). A run that never deferred
  # (--force, an idle game, no signal) keeps the full update and reconcile even when HEAD already equals the target (review of #2689).
  if [[ "${UPDATE_WAIT_DEFERRED:-0}" == 1 || $__ud_superseded -eq 1 ]]; then __UD_WAITED=1; fi
fi

# ── ONE shared lock for every run in this tree: the web Update, Update + Reset, a manual update,
# --rollback and --set-token (all write the checkout, node_modules, dist and data/.env). It is a
# DIFFERENT file from the per-unit locks in deploy/systemd/orwell-ops-*.service (those only dedupe
# repeat triggers of ONE unit — each takes its own /run/orwell-ops-<unit>.lock on fd 9 and then execs
# THIS script), so there is no lock-order cycle with them. flock is per open-file-description: a child
# that re-opened the file would block on its parent's lock. So orwell-update-reset.sh — which holds this
# lock across BOTH its phases and runs this script as a child — hands the open fd down via
# ORWELL_UPDATE_LOCK_FD, and an inherited fd is honoured only when it really is this lock file (a stale
# exported variable cannot bypass the lock). Non-blocking by design: a second run refuses (75) rather
# than queueing a redundant build (except a deferred run that woke after a later run went ahead: it waits, bounded); it never touches the running run's ops status. Released when the
# process exits (the fd dies with it). orwell-update-reset.sh takes the same file — keep them in sync.
UPDATE_LOCK="${ORWELL_UPDATE_LOCK:-/run/orwell-update.lock}"
acquire_update_lock() {
  local held="${ORWELL_UPDATE_LOCK_FD:-}"
  if [[ "$held" =~ ^[0-9]+$ && /proc/self/fd/$held -ef "$UPDATE_LOCK" ]]; then
    # Same file is not enough: an open-but-UNLOCKED descriptor must not bypass serialization. Re-locking
    # the same open file description (the parent's) succeeds; anyone else's lock makes this fail.
    if flock -n "$held" 2>/dev/null; then return 0; fi
    echo "ERROR: the inherited update-lock fd ${held} does not hold ${UPDATE_LOCK} (another run owns it)." >&2
    exit 75
  fi
  command -v flock >/dev/null 2>&1 || { echo "ERROR: flock (util-linux) is required to serialize updates." >&2; exit 1; }
  exec {ORWELL_UPDATE_LOCK_FD}>>"$UPDATE_LOCK" \
    || { echo "ERROR: cannot open the update lock ${UPDATE_LOCK}." >&2; exit 1; }
  # A deferred run that was told a later run went ahead (__UD_SUPERSEDED=1: the rc-10 path only, never a run that merely waited or never deferred) must WAIT for that run to finish: the under-lock check below then decides whether
  # the later run really did this update. Failing fast here (75) would drop the update if the later run failed and reverted (review of #2702).
  # Every other run stays non-blocking. The wait is bounded (ORWELL_UPDATE_LOCK_WAIT seconds, default 3600).
  local _flock_args=(-n)
  if [[ "${__UD_SUPERSEDED:-0}" == 1 ]]; then
    local _w="${ORWELL_UPDATE_LOCK_WAIT:-3600}"
    [[ "$_w" =~ ^[0-9]+$ ]] && { _w="${_w#"${_w%%[!0]*}"}"; _w="${_w:-0}"; }   # ORW-465: leading zeros do not count against the length
    if ! [[ "$_w" =~ ^[0-9]{1,6}$ ]] || (( 10#$_w > 86400 )); then echo "==> ORWELL_UPDATE_LOCK_WAIT=${ORWELL_UPDATE_LOCK_WAIT:-} ignored (not 0 to 86400); using 3600"; _w=3600; fi
    _w=$((10#$_w))
    _flock_args=(-w "$_w")
    echo "==> waiting (up to ${_w}s) for the run that holds the update lock, then re-checking whether it finished this update"
  fi
  if ! flock "${_flock_args[@]}" "$ORWELL_UPDATE_LOCK_FD"; then
    echo "ERROR: another orwell update / rollback / Update + Reset is already running in this tree (lock ${UPDATE_LOCK})." >&2
    echo "       Refusing to run two at once. Watch it with: tail -f ${APP_DIR}/data/ops-update.log — then retry." >&2
    exit 75
  fi
  export ORWELL_UPDATE_LOCK_FD
}
acquire_update_lock
# ORW-488: EVERY run that takes the lock writes a fresh run token, so a deferred update sees that something else changed the box. A plain
# update already wrote one when it went ahead of the wait; the runs that skip the wait (--rollback, --set-token, --no-restart) write theirs here.
if [[ $ROLLBACK -eq 1 || $SET_TOKEN -eq 1 || $NO_RESTART -eq 1 ]] && type update_run_supersede >/dev/null 2>&1; then
  update_run_supersede "$([[ $ROLLBACK -eq 1 ]] && echo rollback || true)" || true
fi

# Service names follow the install: prefer orwell-*, fall back to the legacy bbai-* units when
# that's what is registered (a container provisioned before the rename).
unit_exists() { systemctl list-unit-files "$1" 2>/dev/null | grep -q "$1"; }
if unit_exists orwell-engine.service; then
  ENGINE_SVC="orwell-engine"; FRONTEND_SVC="orwell-frontend"
elif unit_exists bbai-engine.service; then
  ENGINE_SVC="bbai-engine"; FRONTEND_SVC="bbai-frontend"
else
  ENGINE_SVC="orwell-engine"; FRONTEND_SVC="orwell-frontend"
fi

PREV_FILE="${APP_DIR}/data/.update-prev"      # the last good SHA (data/ survives updates)
PREV_DIST="${APP_DIR}/dist.prev"              # the last good build output — stamped with PREV_FILE's SHA
STAGED_DIST="${APP_DIR}/dist.staging"         # the RUNNING build, held aside while an update is in flight
DIST_STAMP=".orwell-build-sha"                # inside dist.prev / dist.staging: the SHA that build came from
DEPS_STAMP="${APP_DIR}/dist/.orwell-deps-stamp"   # ORW-229: what the last FULLY successful update installed (see below)
PLAY_DIR="${APP_DIR}/frontend/web"            # ORW-229: the React /play app (absent on commits that predate it)
PLAY_DIST="${PLAY_DIR}/dist"                  # what the front end serves at /play
PLAY_NEXT="${PLAY_DIR}/dist.next"             # a finished build waiting for the commit point
PLAY_PREV="${PLAY_DIR}/dist.prev"             # the build it replaced (reused by --rollback / an update back)
PLAY_STAMP=".orwell-web-inputs"               # inside a /play build: the fingerprint of the inputs it was built from
ENV_FILE="${APP_DIR}/data/.env"

# Wire git to read GIT_TOKEN from data/.env at use time (A4/ruling #17). Idempotent; also the
# self-heal for installs that predate the private flip: once the token line exists, every
# `git fetch/pull` in this script just works — no re-prompt, no token in any URL/.git/config.
wire_credential_helper() {
  grep -qs '^GIT_TOKEN=' "$ENV_FILE" || return 0
  git config --system credential.helper \
    '!f(){ echo username=x-access-token; echo "password=$(sed -n s/^GIT_TOKEN=//p '"${APP_DIR}"'/data/.env)"; };f'
}

# F4 self-heal (hit on a real box, 2026-06-11): the installer chowns the checkout to the
# `orwell` user while this script runs git as ROOT — git >=2.35 refuses every fetch/reset with
# "dubious ownership" unless the path is marked safe. The fixed installer wires this at install
# time; the updater wires it too, BEFORE its first git call, so every box installed before the
# fix heals on its next update. (A box already wedged needs the one manual bootstrap —
# `git config --system --add safe.directory <APP_DIR>` — to fetch THIS version; never again
# after that.) Idempotent: added once.
wire_safe_directory() {
  git config --system --get-all safe.directory 2>/dev/null | grep -qx "$APP_DIR" \
    || git config --system --add safe.directory "$APP_DIR"
}
wire_safe_directory

# ── --set-token (A4): persist/rotate the deploy PAT, wire the helper, exit. ───────────────────
if [[ "$SET_TOKEN" -eq 1 ]]; then
  TOKEN="${GIT_TOKEN:-}"
  if [[ -z "$TOKEN" && -r /tmp/orwell-token ]]; then
    TOKEN="$(sed -n 's/^GIT_TOKEN=//p' /tmp/orwell-token | tail -1)"
    rm -f /tmp/orwell-token
  fi
  if [[ -z "$TOKEN" ]]; then
    if tui_active; then
      wt_password TOKEN "Deploy token (fine-grained PAT, Contents: Read-only on the repo):" || { echo "cancelled."; exit 0; }
    elif [[ -t 0 ]]; then
      read -rs -p "Deploy token (fine-grained PAT, Contents: Read-only on the repo): " TOKEN; echo
    fi
  fi
  [[ -n "$TOKEN" ]] || { echo "ERROR: --set-token needs GIT_TOKEN=<pat> (or a TTY to prompt)." >&2; exit 1; }
  mkdir -p "${APP_DIR}/data"
  # This path runs as root, so a freshly created/renamed data/.env would be root-owned and the
  # unprivileged service could no longer read its own config. Keep the owner/group of the existing
  # file (or, for a first token, of the data dir the installer chowned to the service user).
  OWNER_REF="$ENV_FILE"; [[ -e "$OWNER_REF" ]] || OWNER_REF="${APP_DIR}/data"
  touch "$ENV_FILE"; chmod 600 "$ENV_FILE"
  # Rotate in place: drop any previous GIT_TOKEN line, then append the new one. The temp file holds
  # the token, so it is removed on any exit.
  TMP_ENV="$(mktemp "${APP_DIR}/data/.env.XXXXXX")"
  # ORW-1048: the temp-file cleanup must not displace the run record: the trap removes the file, then records.
  trap 'rm -f "$TMP_ENV"; ops_run_record_exit' EXIT
  trap 'exit 130' INT TERM
  grep -v '^GIT_TOKEN=' "$ENV_FILE" > "$TMP_ENV" || true
  printf 'GIT_TOKEN=%s\n' "$TOKEN" >> "$TMP_ENV"
  chmod 600 "$TMP_ENV"
  chown --reference="$OWNER_REF" "$TMP_ENV" 2>/dev/null || true
  mv "$TMP_ENV" "$ENV_FILE"
  trap ops_run_record_exit EXIT
  wire_credential_helper
  echo "==> deploy token saved to ${ENV_FILE} and git credential helper wired."
  echo "    Rotation: re-run 'orwell-update.sh --set-token' (fine-grained PATs cap at one year)."
  exit 0
fi

wire_credential_helper

# ── Update / rollback safety net ───────────────────────────────────────────────────────────────
# An update dirties three things; each step sets its flag BEFORE it runs, so a revert only redoes what
# the failed run could have damaged. (A fetch that failed on a network blip must not trigger an
# `npm ci` that needs the same network and deletes node_modules for nothing.)
ENGINE_DIRTY=0   # `npm ci` deletes node_modules first
FE_DIRTY=0       # pip install into frontend/.venv
DIST_DIRTY=0     # `npm run build` rewrites dist/
HOST_TOUCHED=0   # the host reconcile (units, log policy, login panel) started — it is NOT undone by a revert

# >>> install-recipe (ORW-1597: part of the install record — see install_recipe_fp)
install_frontend_deps() {   # cwd = frontend/
  # Pinned lockfile first (audit E83): updates re-install exactly what CI tested, never a blind
  # re-resolution of unpinned ranges.
  if [[ -f requirements.lock.txt ]]; then
    lowprio ./.venv/bin/pip install -q -r requirements.lock.txt
  else
    lowprio ./.venv/bin/pip install -q -r requirements.txt
  fi
}
# <<< install-recipe

# ORW-1459 — the CI gate. ci_gate_state <sha> prints green | running | failed:<conclusion> | none | unknown:<why>. Only `green` (the newest
# `ci-gate` check run on that commit completed with conclusion success) lets a commit deploy; every other word, including an API error or
# a token that may not read checks (HTTP 403/404), means NOT green. The token goes to curl on stdin (never argv, never printed).
# ORW-1700: one line per GitHub REST call, named by the phase that made it (API_PHASE), so the update log can say where the anonymous 60 an hour goes.
# The file is named by the main shell's pid ($$ is the same inside $(...)), so the calls made in subshells count too.
_api_note() {
  [[ -z "${API_PHASE:-}" ]] || printf '%s\n' "$API_PHASE" >> "${TMPDIR:-/tmp}/orwell-api-calls.$$" 2>/dev/null || true
}
_api_calls_summary() {
  local f="${TMPDIR:-/tmp}/orwell-api-calls.$$" p out=""
  [[ -s "$f" ]] || { rm -f "$f"; return 0; }
  for p in ci-gate wait provenance fallback; do out+="${out:+, }${p} $(grep -cx "$p" "$f" 2>/dev/null || true)"; done
  echo "==> GitHub API calls this update: ${out}"
  rm -f "$f"
}
ci_gate_api() {   # <path> -> the body on stdout; on any HTTP/network failure returns 1 and prints "ERR <what>" instead
  local tok="${GIT_TOKEN:-}" out rc code body anon=0
  [[ -n "$tok" ]] || tok="$(sed -n 's/^GIT_TOKEN=//p' "${APP_DIR}/data/.env" 2>/dev/null | tail -1)"
  [[ -n "$tok" ]] || anon=1          # no token: go anonymous at once (the repo is public)
  while :; do
    if [[ $anon -eq 1 ]]; then tok=""; fi
    _api_note
    out="$( { [[ -z "$tok" ]] || printf 'header = "Authorization: Bearer %s"\n' "$tok"; } | curl -sS -K - --max-time 20 \
        -H 'Accept: application/vnd.github+json' -H 'X-GitHub-Api-Version: 2022-11-28' -w '\n%{http_code}' \
        "${ORWELL_CI_API:-https://api.github.com}$1" 2>/dev/null)"; rc=$?
    code="${out##*$'\n'}"; body="${out%$'\n'*}"
    # A rejected token (401 Bad credentials, or 403) says nothing about the commit: ask again with no token; the public repo answers.
    if [[ $anon -eq 0 && ( "$code" == "401" || "$code" == "403" ) ]]; then anon=1; continue; fi
    break
  done
  if [[ $rc -eq 0 && "$code" == "200" ]]; then printf '%s' "$body"; return 0; fi
  if [[ "$code" == "429" || ( "$code" == "403" && "$body" == *[Rr]ate\ limit* ) ]]; then
    printf 'ERR HTTP %s: the GitHub API rate limit is exhausted (anonymous calls are limited to 60 an hour per address); retry later' "$code"
  else
    printf 'ERR HTTP %s (curl rc %s)' "${code:-none}" "$rc"
  fi
  return 1
}
ci_gate_repo() { printf '%s' "${ORWELL_CI_REPO:-$(git -C "$APP_DIR" remote get-url origin 2>/dev/null | sed -E 's#^.*github\.com[:/]##; s#\.git$##')}"; }
# ORW-1700: the newest BRANCH commits (newest first, at most $2) from the repository's public atom feed. It is a web page, not the REST API, so it spends none of the
# 60 anonymous calls an hour. Prints one full sha per line and returns 0; prints nothing and returns 1 for any doubt (the caller then asks the API as before).
# The feed can lag the tip: it is used only when its first commit is the tip the git server reports now; every candidate's ci-gate state is still read from the API.
ci_gate_atom_list() {   # $1 owner/name · $2 how many
  local feed shas tip proto="=https"
  [[ "${ORWELL_CI_GATE_ATOM:-1}" != 0 && -n "$1" ]] || return 1
  [[ -z "${ORWELL_CI_WEB:-}" ]] || proto="=http,https"   # only a test points the feed at a local http server
  feed="$(curl -fsS -L --proto "$proto" --proto-redir "$proto" --connect-timeout 5 --max-time 15 --max-filesize 2097152 "${ORWELL_CI_WEB:-https://github.com}/${1}/commits/${BRANCH}.atom" 2>/dev/null)" || return 1
  shas="$(printf '%s' "$feed" | grep -o 'Grit::Commit/[0-9a-f]\{40\}' | sed 's#.*/##' | head -n "${2:-15}" || true)"
  [[ -n "$shas" ]] || return 1
  # A feed that lags the branch would pick an older green commit and call it success (a rollback when the box is already newer): the feed's first commit
  # must be the branch tip the git server reports now (git protocol, not the REST API: no 60-an-hour limit). Any mismatch or doubt: the REST list.
  tip="$(git -C "$APP_DIR" ls-remote origin "refs/heads/${BRANCH}" 2>/dev/null | awk 'NR==1{print $1}')" || return 1
  [[ "$tip" =~ ^[0-9a-f]{40}$ && "$tip" == "$(printf '%s\n' "$shas" | head -n 1)" ]] || return 1
  printf '%s\n' "$shas"
}
ci_gate_state() {
  local repo body; repo="$(ci_gate_repo)"
  [[ -n "$repo" ]] || { echo "unknown:no repository"; return 0; }
  body="$(ci_gate_api "/repos/${repo}/commits/$1/check-runs?check_name=ci-gate&filter=latest&per_page=10")" \
    || { echo "unknown:${body#ERR } reading the ci-gate check"; return 0; }
  printf '%s' "$body" | python3 -c '
import json, sys
try:
    runs = json.load(sys.stdin).get("check_runs") or []
except Exception:
    print("unknown:unreadable reply"); sys.exit(0)
runs = [r for r in runs if r.get("name") == "ci-gate"]
if not runs:
    print("none"); sys.exit(0)
r = max(runs, key=lambda x: (x.get("started_at") or "", x.get("id") or 0))
if r.get("status") != "completed":
    print("running")
elif r.get("conclusion") == "success":
    print("green")
else:
    print("failed:%s" % (r.get("conclusion") or "unknown"))
' 2>/dev/null || echo "unknown:parser failed"
}
# Sets TARGET to the newest green commit on BRANCH, or returns 1 with a plain message naming the tip and its CI state.
ci_gate_refuse() { UPDATE_REFUSED="refusing to update: $1"; echo "ERROR: ${UPDATE_REFUSED}" >&2; }
ci_gate_pick() {
  local repo list sha st tip="" tip_st="" depth="${ORWELL_CI_GATE_DEPTH:-15}" seen=0
  API_PHASE=ci-gate
  if [[ -n "${CI_GATE_PICKED:-}" ]]; then   # the early already-live check picked it; do not spend more API calls
    git -C "$APP_DIR" fetch --depth 1 origin "$CI_GATE_PICKED" || { echo "ERROR: cannot fetch the green commit ${CI_GATE_PICKED}" >&2; return 1; }
    TARGET="$(git -C "$APP_DIR" rev-parse --verify --quiet 'FETCH_HEAD^{commit}' || true)"; [[ -n "$TARGET" ]]; return
  fi
  rm -f "${TMPDIR:-/tmp}/orwell-api-calls.$$"   # this update's first count: never inherit a file a dead update with the same pid left
  repo="$(ci_gate_repo)"
  list="$(ci_gate_atom_list "$repo" "$depth")" || list=""   # ORW-1700: the recent-commits list from the public feed first: no API call
  if [[ -n "$list" ]]; then :
  elif list="$(ci_gate_api "/repos/${repo}/commits?sha=${BRANCH}&per_page=${depth}")"; then
    list="$(printf '%s' "$list" | python3 -c 'import json,sys
for c in json.load(sys.stdin): print(c["sha"])' 2>/dev/null)" || list="ERR unreadable reply"
  fi
  if [[ -z "$list" || "$list" == ERR* ]]; then
    ci_gate_refuse "cannot list the recent ${BRANCH} commits to check their CI (${list#ERR }). An unknown CI state is never treated as green. Run with --skip-ci-gate (or ORWELL_UPDATE_SKIP_CI_GATE=1) to override on purpose, or REF=<sha> to pin."
    return 1
  fi
  for sha in $list; do
    st="$(ci_gate_state "$sha")"
    if [[ $seen -eq 0 ]]; then tip="$sha"; tip_st="$st"; seen=1; fi
    echo "==> ci-gate ${sha:0:12}: ${st}"
    case "$st" in
      green)
        if [[ "$sha" != "$tip" ]]; then
          echo "==> the ${BRANCH} tip ${tip:0:12} is not green (ci-gate: ${tip_st}); deploying the newest green commit ${sha:0:12} instead"
        fi
        git -C "$APP_DIR" fetch --depth 1 origin "$sha" || { echo "ERROR: cannot fetch the green commit ${sha}" >&2; return 1; }
        TARGET="$(git -C "$APP_DIR" rev-parse --verify --quiet 'FETCH_HEAD^{commit}' || true)"
        [[ -n "$TARGET" ]] || return 1
        CI_GATE_PICKED="$TARGET"
        return 0 ;;
      unknown:*) ci_gate_refuse "cannot verify the CI state of ${sha:0:12} (${st#unknown:}). An unknown CI state is never treated as green. Override on purpose with --skip-ci-gate or ORWELL_UPDATE_SKIP_CI_GATE=1, or pin REF=<sha>."
                 return 1 ;;
    esac
  done
  ci_gate_refuse "no green ci-gate among the last ${depth} ${BRANCH} commits. The tip ${tip:0:12} has ci-gate state: ${tip_st}. Wait for CI, or override on purpose with --skip-ci-gate / ORWELL_UPDATE_SKIP_CI_GATE=1, or pin REF=<sha>."
  return 1
}

# Sets TARGET to what to reset to. `git fetch origin <tag>` lands the ref in FETCH_HEAD ONLY (no local
# tag is created), so the old `git reset --hard <tag>` exited 128 — resolve what was fetched to a commit
# SHA and reset to that. Annotated tags peel to their commit; a full SHA is fetched directly. An
# abbreviated SHA (or a SHA the server will not serve unadvertised) is resolved after fetching tags +
# branches — and, because this checkout is shallow (--depth 1, like the branch fetch), after deepening
# to the full history if it is older than the shallow tip. The PREVIOUS commit stays available for
# --rollback via the refs/orwell/update-prev pin written by commit_rollback_pair.
fetch_target() {
  if [[ -n "$REF" ]]; then
    TARGET=""
    if git -C "$APP_DIR" fetch --depth 1 origin "$REF"; then
      TARGET="$(git -C "$APP_DIR" rev-parse --verify --quiet 'FETCH_HEAD^{commit}' || true)"
    else
      echo "==> '${REF}' is not an advertised tag/branch — fetching tags + branches to resolve it as a commit"
      git -C "$APP_DIR" fetch --tags origin
      TARGET="$(git -C "$APP_DIR" rev-parse --verify --quiet "${REF}^{commit}" || true)"
      if [[ -z "$TARGET" && "$(git -C "$APP_DIR" rev-parse --is-shallow-repository)" == "true" ]]; then
        echo "==> not in the shallow checkout — fetching the full history to resolve it"
        git -C "$APP_DIR" fetch --unshallow --tags origin
        TARGET="$(git -C "$APP_DIR" rev-parse --verify --quiet "${REF}^{commit}" || true)"
      fi
    fi
    if [[ -z "$TARGET" ]]; then
      echo "ERROR: REF='${REF}' does not resolve to a commit on origin (tag, full SHA, or abbreviated SHA expected)." >&2
      return 1
    fi
    echo "==> REF ${REF} -> ${TARGET}"
  else
    git -C "$APP_DIR" fetch --depth 1 origin "$BRANCH"
    if [[ $SKIP_CI_GATE -eq 1 ]]; then
      echo "WARNING: CI GATE OVERRIDDEN (--skip-ci-gate / ORWELL_UPDATE_SKIP_CI_GATE=1): deploying origin/${BRANCH} ($(git -C "$APP_DIR" rev-parse --short=12 "origin/${BRANCH}" 2>/dev/null || echo '?')) without checking its ci-gate." >&2
      TARGET="origin/${BRANCH}"
    else
      ci_gate_pick || return 1
    fi
  fi
}

# ORW-1473: how the target commit relates to what is deployed (the checkout HEAD). Prints one word:
#   same     the target IS the deployed commit
#   behind   the target is an ANCESTOR of the deployed commit (the deployed one contains it: an update to it would move prod back)
#   ahead    the deployed commit is an ancestor of the target (a normal forward update)
#   unknown  neither (diverged), or the history needed to tell is not in the checkout. Never treated as "behind".
# The checkout is shallow, so an ancestry question needs both histories deepened first (bounded: ORWELL_UPDATE_ANCESTRY_DEPTH, default 300).
update_target_relation() {   # $1 = the full target sha
  local t="$1" h d
  h="$(git -C "$APP_DIR" rev-parse HEAD 2>/dev/null)" || { echo unknown; return 0; }
  [[ -n "$t" ]] || { echo unknown; return 0; }
  [[ "$t" == "$h" ]] && { echo same; return 0; }
  d="${ORWELL_UPDATE_ANCESTRY_DEPTH:-300}"; [[ "$d" =~ ^[0-9]{1,5}$ ]] || d=300
  if [[ "$(git -C "$APP_DIR" rev-parse --is-shallow-repository 2>/dev/null)" == "true" ]]; then
    git -C "$APP_DIR" fetch -q --depth="$d" origin "$h" >/dev/null 2>&1 || true
    git -C "$APP_DIR" fetch -q --depth="$d" origin "$t" >/dev/null 2>&1 || true
  elif ! git -C "$APP_DIR" cat-file -e "${t}^{commit}" 2>/dev/null; then
    git -C "$APP_DIR" fetch -q origin "$t" >/dev/null 2>&1 || true   # a full clone that does not hold the target yet
  fi
  if git -C "$APP_DIR" merge-base --is-ancestor "$t" "$h" 2>/dev/null; then echo behind
  elif git -C "$APP_DIR" merge-base --is-ancestor "$h" "$t" 2>/dev/null; then echo ahead
  else echo unknown; fi
  return 0
}

# ── Release version (decision record 0026): day-numbered version MAJOR.DAY.N, computed HERE from enough real
# history and stamped into frontend/BUILD_INFO.json, which the app reports on /api/version. The checkout is
# shallow (--depth 1), so N (the commit's position among main's first-parent commits that day) needs the day's
# history fetched first: widen --shallow-since until an earlier day is visible, last resort --unshallow.
# Fail open like the other guards: no python3 / no git history => no stamp, the app falls back (never blocks an update).
ORWV_TMP=""
release_tool() {   # the version module OF THE TARGET commit (the checkout still holds the old one until the reset)
  [[ -n "$ORWV_TMP" && -s "$ORWV_TMP" ]] && return 0
  command -v python3 >/dev/null 2>&1 || return 1
  ORWV_TMP="$(mktemp /tmp/orwell-version.XXXXXX.py)" || return 1
  if ! git -C "$APP_DIR" show "$1:frontend/src/orwell_version.py" > "$ORWV_TMP" 2>/dev/null; then
    rm -f "$ORWV_TMP"; ORWV_TMP=""; return 1
  fi
}
release_cleanup() { [[ -z "$ORWV_TMP" ]] || rm -f "$ORWV_TMP"; ORWV_TMP=""; }
# release_compute <rev>: prints the JSON record, deepening history as needed. rc 0 exact, 1 unavailable.
release_compute() {
  local rev="$1" days json rc
  release_tool "$rev" || return 1
  for days in 2 7 31 366 unshallow; do
    json="$(python3 "$ORWV_TMP" compute "$APP_DIR" "$rev" 2>/dev/null)" && rc=0 || rc=$?
    [[ $rc -eq 0 ]] && { printf '%s' "$json"; return 0; }
    [[ "$(git -C "$APP_DIR" rev-parse --is-shallow-repository 2>/dev/null)" == "true" ]] || break
    if [[ "$days" == "unshallow" ]]; then
      git -C "$APP_DIR" fetch --unshallow origin >/dev/null 2>&1 || break
    else
      git -C "$APP_DIR" fetch --shallow-since="$(date -u -d "-${days} days" +%Y-%m-%dT%H:%M:%SZ)" origin "${BRANCH}" >/dev/null 2>&1 || true
    fi
  done
  return 1
}
# Plan the release before anything is touched: print version + the PRs merged since the build that is live now,
# and refuse a version LOWER than the live one unless this is an explicit rollback / pin / ORWELL_ALLOW_DOWNGRADE=1.
release_plan() {
  local rev="$1" json new live live_v cmp
  REL_JSON=""
  json="$(release_compute "$rev")" || { echo "NOTE: release version not computed (no python3 or no usable history) — the app derives it itself."; return 0; }
  REL_JSON="$json"
  new="$(printf '%s' "$json" | python3 -c 'import json,sys;print(json.load(sys.stdin)["version"])')"
  live="$(python3 "$ORWV_TMP" live "$APP_DIR" 2>/dev/null)"; live_v="${live%% *}"
  echo "==> release ${new} (commit ${rev})${live_v:+ — live is ${live_v}}"
  if [[ -n "$live_v" ]]; then
    cmp="$(python3 "$ORWV_TMP" cmp "$new" "$live_v" 2>/dev/null || true)"
    if [[ "$cmp" == "-1" ]]; then
      if [[ $ROLLBACK -eq 1 || -n "${REF:-}" || "${ORWELL_ALLOW_DOWNGRADE:-}" == "1" ]]; then
        echo "NOTE: ${new} is LOWER than the live ${live_v} — allowed (explicit rollback / pinned REF / ORWELL_ALLOW_DOWNGRADE=1)."
      else
        echo "ERROR: refusing to deploy ${new}: it is LOWER than the live ${live_v}. Use --rollback, REF=<sha>, or ORWELL_ALLOW_DOWNGRADE=1 if this is intended." >&2
        return 1
      fi
    fi
  fi
  echo "==> merged since ${live_v:-the previous build}:"
  if git -C "$APP_DIR" cat-file -e "${PREV_SHA}^{commit}" 2>/dev/null && git -C "$APP_DIR" merge-base --is-ancestor "$PREV_SHA" "$rev" 2>/dev/null; then
    git -C "$APP_DIR" log --first-parent --format='    %s' "${PREV_SHA}..${rev}" | head -60
  else
    echo "    (the previous build is not an ancestor in the fetched history — no notes)"
  fi
}
# Write the stamp for the checkout now at HEAD (best effort; no stamp => the app falls back by itself).
release_stamp() {
  local out="${APP_DIR}/frontend/BUILD_INFO.json"
  release_compute HEAD >/dev/null || { rm -f "$out"; return 0; }   # deepens the history until N is exact
  if python3 "$ORWV_TMP" write "$APP_DIR" HEAD "$out" >/dev/null 2>&1; then
    chmod 644 "$out" 2>/dev/null || true
    echo "==> stamped $(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["version"])' "$out") into frontend/BUILD_INFO.json"
  else
    rm -f "$out"   # history too shallow to be exact: never leave a stamp that belongs to another commit
  fi
}

# Every build is stamped (dist/.orwell-build-sha) with the SHA it was built from: written after a good
# build, and removed BEFORE one starts so a partial dist is never stamped.
stamp_dist() { git -C "$APP_DIR" rev-parse HEAD > "${APP_DIR}/dist/${DIST_STAMP}"; }

# Hold the RUNNING build aside for this attempt. It is the only copy a failed update can restore, and it
# never touches dist.prev — the rollback pair is replaced only when an update fully succeeds
# (commit_rollback_pair), so a failed attempt cannot pair an older SHA with a newer build. The stamp
# is kept only if it proves this build came from the SHA being left (HEAD); a build with no stamp, or
# another SHA's, is still restorable on failure but is never trusted as a rollback target.
snapshot_running_dist() {
  rm -rf "$STAGED_DIST"
  [[ -d "${APP_DIR}/dist" ]] || return 0
  cp -a "${APP_DIR}/dist" "$STAGED_DIST"
  if [[ "$(cat "${STAGED_DIST}/${DIST_STAMP}" 2>/dev/null || true)" != "$PREV_SHA" ]]; then
    rm -f "${STAGED_DIST}/${DIST_STAMP}"
  fi
}

# ── ORW-229 — fast updates: skip the reinstalls and rebuilds a commit does not need ────────────────────
# Measured on the production box: every update ran `npm ci` (35-50 s, once 2 min) and `pip install`
# (several seconds), although the lockfiles almost never change. The deps stamp (DEPS_STAMP, beside the
# build stamp in the root-owned dist/) records, for the last update that FULLY succeeded:
#   engine_inputs / engine_deps / frontend_inputs — what each step consumed at that commit: the git object
#       ids of the tracked files it reads, plus the tool versions;
#   engine_tree / engine_dist / frontend_tree — what the step LEFT on disk: npm's own hidden lockfile
#       (node_modules/.package-lock.json, rewritten by every npm ci / install / prune), the bytes of the
#       engine build, and the venv's installed-distribution list.
# A step is skipped only when BOTH match: the target commit feeds it exactly the same inputs AND the tree
# on disk is byte-for-byte the one that update left (a manual npm/pip run, a re-run installer or a
# half-finished install all change the witness). The stamp is read and DELETED before this run touches
# anything (and by --rollback) and written again only after the commit point, so a missing stamp — the
# first run with this updater, a fresh install, or a previous update / rollback that failed, was reverted
# or was interrupted — always means the full reinstall, exactly as before. It is only believed when it, and
# the trees it vouches for, belong to the account running this updater and nobody else can write them.
DEPS_STAMP_TEXT=""
ENGINE_INPUTS_FP=""; ENGINE_DEPS_FP=""; FRONTEND_DEPS_FP=""
PLAY_TMP=""                                   # the /play temp build dir while one exists (removed on every exit path)

_fp_sum() { { sha256sum 2>/dev/null || shasum -a 256 2>/dev/null; } | cut -d' ' -f1; }
# Both the same KNOWN value ("" / "none" = could not be computed, never a match).
_same() { [[ -n "$1" && "$1" != none && "$1" == "$2" ]]; }
# A key of the stamp this run read at its start (hex digests / SHAs only; anything else reads as "").
stamp_get() { sed -n "s/^${1}=\([0-9a-f]\{40,64\}\)\$/\1/p" <<<"$DEPS_STAMP_TEXT" | tail -n1; }
# Owned by the account running this updater (root in production) and not group/other-writable, so no other
# account — e.g. the service user, on a box whose code tree predates the root-owned layout — can have planted
# or edited it. The ownership pass later in this run fixes such a tree; until then the stamp is not believed.
_owned_by_us() {
  local st
  [[ -e "$1" && ! -L "$1" ]] || return 1
  st="$(stat -c '%u %a' -- "$1" 2>/dev/null)" || return 1
  [[ "${st%% *}" == "$(id -u)" ]] && (( (8#${st##* } & 8#022) == 0 ))
}
read_deps_stamp() {
  local p
  for p in "$DEPS_STAMP" "${APP_DIR}/dist" "${APP_DIR}/node_modules" "${APP_DIR}/frontend/.venv"; do
    _owned_by_us "$p" || return 0
  done
  if [[ -f "$DEPS_STAMP" ]]; then head -c 4096 "$DEPS_STAMP" || true; fi
  return 0
}

# Engine inputs: every tracked top-level entry at HEAD EXCEPT the ones that never reach dist/ or
# node_modules (the Python front end, deploy scripts, docs, tests, BDD steps, CI + agent config, root
# *.md). Deny by default: a new top-level file or dir counts as an input until it is listed here. Plus
# node + npm: a node upgrade changes the native addons `npm ci` would fetch.
_ENGINE_NOT_INPUTS='^(frontend|deploy|docs|tests|features|[.]github|[.]claude)$|[.]md$'
engine_inputs_fp() {
  local tree; tree="$(git -C "$APP_DIR" ls-tree HEAD 2>/dev/null)" || { echo none; return 0; }
  { node -v || true; npm -v || true; awk -F'\t' -v re="$_ENGINE_NOT_INPUTS" '$2 !~ re' <<<"$tree"; } 2>/dev/null | _fp_sum
}
# What `npm ci` itself consumes, plus this updater's install recipe (how it installs, ORW-1597).
# The npm environment and config that change what an install produces: npm_config_* / NPM_CONFIG_* (registry,
# omit/include, ignore-scripts, ...), ONNXRUNTIME_NODE_INSTALL*, NODE_ENV, and the user + global npmrc files.
# Only ever hashed (an npmrc or an npm_config_ value can hold a registry token). Computed once per run.
_NPM_ENV_FP=""
npm_env_fp() {
  local f
  if [[ -z "$_NPM_ENV_FP" ]]; then
    _NPM_ENV_FP="$( {
      env | LC_ALL=C grep -E '^(npm_config_|NPM_CONFIG_|ONNXRUNTIME_NODE_INSTALL|NODE_ENV=)' | LC_ALL=C sort || true
      for f in "${HOME:-/root}/.npmrc" "$(npm config get userconfig 2>/dev/null || true)" "$(npm config get globalconfig 2>/dev/null || true)"; do
        if [[ -n "$f" && -f "$f" ]]; then printf 'npmrc %s %s\n' "$f" "$(_fp_sum < "$f")"; fi
      done
    } 2>/dev/null | _fp_sum )"
  fi
  printf '%s' "$_NPM_ENV_FP"
}
engine_deps_fp() {
  local tree; tree="$(git -C "$APP_DIR" ls-tree HEAD -- package.json package-lock.json npm-shrinkwrap.json patches .npmrc 2>/dev/null)" || { echo none; return 0; }
  { node -v || true; npm -v || true; printf 'recipe=%s\nnpmenv=%s\n%s\n' "$__INSTALL_RECIPE_FP" "$(npm_env_fp)" "$tree"; } 2>/dev/null | _fp_sum
}
# What install_frontend_deps consumes, plus the venv's interpreter and this updater's install recipe.
frontend_deps_fp() {
  local tree; tree="$(git -C "$APP_DIR" ls-tree HEAD -- frontend/requirements.lock.txt frontend/requirements.txt 2>/dev/null)" || { echo none; return 0; }
  { "${APP_DIR}/frontend/.venv/bin/python" -V || true; printf 'recipe=%s\n%s\n' "$__INSTALL_RECIPE_FP" "$tree"; } 2>/dev/null | _fp_sum
}
# What the /play build consumes: all of frontend/web (lockfile, src, config) and frontend/static/js (the
# classic markdown module /play imports through its `@classic` alias), plus node + npm and this updater's install recipe.
play_inputs_fp() {
  local tree; tree="$(git -C "$APP_DIR" ls-tree HEAD -- frontend/web frontend/static/js 2>/dev/null)" || { echo none; return 0; }
  { node -v || true; npm -v || true; printf 'recipe=%s\nnpmenv=%s\n%s\n' "$__INSTALL_RECIPE_FP" "$(npm_env_fp)" "$tree"; } 2>/dev/null | _fp_sum
}
# ORW-498: the same inputs WITHOUT the updater's install recipe: what a --rollback matches a kept build on (a new recipe's hash never equals the old one's).
play_source_fp() {
  local tree; tree="$(git -C "$APP_DIR" ls-tree HEAD -- frontend/web frontend/static/js 2>/dev/null)" || { echo none; return 0; }
  { node -v || true; npm -v || true; printf 'npmenv=%s\n%s\n' "$(npm_env_fp)" "$tree"; } 2>/dev/null | _fp_sum
}
# Every entry under a tree: directories by name, files and links by name + size + mtime (+ link target), so a file
# edited in place shows even when npm's / pip's own records stay the same. Bytecode caches are not package content.
_tree_listing() {
  find "$1" -xdev -name __pycache__ -prune -o -type d -printf 'd %P\n' -o ! -name '*.pyc' -printf '%y %P %s %T@ %l\n' 2>/dev/null \
    | LC_ALL=C sort
}
engine_tree_witness() {   # npm's hidden lockfile (rewritten by every npm ci / install / prune) + the whole tree
  local d="${APP_DIR}/node_modules"
  if [[ -f "${d}/.package-lock.json" && ! -L "${d}/.package-lock.json" ]]; then
    { _fp_sum < "${d}/.package-lock.json"; _tree_listing "$d"; } | _fp_sum
  else
    echo none
  fi
}
dist_witness() {
  local d="${APP_DIR}/dist"
  if [[ -f "${d}/main.js" && -f "${d}/embedWorker.js" ]]; then cat "${d}/main.js" "${d}/embedWorker.js" | _fp_sum; else echo none; fi
}
frontend_tree_witness() {   # the venv's site-packages: installed distributions and every package file
  local sp
  for sp in "${APP_DIR}/frontend/.venv/lib"/python*/site-packages; do
    [[ -d "$sp" ]] || continue
    _tree_listing "$sp" | _fp_sum
    return 0
  done
  echo none
}

# What the engine step has to do for HEAD. Prints <plan>:<why>:
#   reuse  nothing dist/ or node_modules depends on changed — keep both, no npm at all;
#   chain  the dependencies did not change (node_modules is exactly the pruned runtime tree the last update
#          left), only the code did — put back just the build tools `npm prune` removed, from the local npm
#          cache, instead of a full `npm ci` that deletes and re-downloads everything;
#   full   anything else — the full `npm ci`, as before.
engine_plan() {
  if [[ -z "$DEPS_STAMP_TEXT" ]]; then
    echo "full:no record of a completed update (the first run with this updater, or the last update / rollback did not finish)"; return 0
  fi
  if ! _same "$(stamp_get engine_tree)" "$(engine_tree_witness)"; then echo "full:node_modules is not the tree the last successful update left"; return 0; fi
  if ! _same "$(stamp_get engine_deps)" "$ENGINE_DEPS_FP"; then echo "full:package.json, package-lock.json, patches/ or the node / npm version changed"; return 0; fi
  if _same "$(stamp_get engine_inputs)" "$ENGINE_INPUTS_FP" && _same "$(stamp_get engine_dist)" "$(dist_witness)"; then echo "reuse:"; return 0; fi
  echo "chain:"
}
frontend_deps_unchanged() {
  [[ -n "$DEPS_STAMP_TEXT" ]] && _same "$(stamp_get frontend_inputs)" "$FRONTEND_DEPS_FP" \
    && _same "$(stamp_get frontend_tree)" "$(frontend_tree_witness)"
}
# Written only after the commit point. The input fingerprints are the ones this run planned with; the
# witnesses are taken now, from what the run leaves behind.
write_deps_stamp() {
  local tmp
  [[ -d "${APP_DIR}/dist" && ! -L "${APP_DIR}/dist" ]] || return 1
  tmp="$(mktemp "${APP_DIR}/dist/.orwell-deps-stamp.XXXXXX")" || return 1
  if printf 'sha=%s\nengine_inputs=%s\nengine_deps=%s\nengine_tree=%s\nengine_dist=%s\nfrontend_inputs=%s\nfrontend_tree=%s\n' \
       "$(git -C "$APP_DIR" rev-parse HEAD)" "${ENGINE_INPUTS_FP:-none}" "${ENGINE_DEPS_FP:-none}" \
       "$(engine_tree_witness)" "$(dist_witness)" "${FRONTEND_DEPS_FP:-none}" "$(frontend_tree_witness)" > "$tmp" \
     && chmod 644 "$tmp" && mv -f "$tmp" "$DEPS_STAMP"; then
    return 0
  fi
  rm -f "$tmp"
  return 1
}

# ── ORW-229 — the React /play app (frontend/web; the front end serves frontend/web/dist at /play) ───────
# Built only when the target commit has frontend/web/package.json, and NON-FATALLY: a failed build logs a
# warning and the update carries on — the classic UI is the game, and /play keeps its current build (or its
# "not built yet" 503 page if it never had one). Skipped when nothing it is built from changed. It builds a
# clean export of the commit in a temp dir, so the live dist/ is never emptied or half-written while vite
# runs; the finished build waits in dist.next and goes live only after the commit point (swap_play_app),
# so a failed or reverted update never changes what /play serves. Each build carries the fingerprint of its
# inputs (PLAY_STAMP).
play_build_fp() {   # the inputs fingerprint a /play build dir was made from; "" unless it is a complete build
  [[ -f "${1}/index.html" && -f "${1}/${PLAY_STAMP}" && ! -L "${1}/${PLAY_STAMP}" ]] || return 0
  # ORW-497: believed only when the dir and its stamp belong to whoever runs this updater (root) and no group/other can write them
  _owned_by_us "$1" && _owned_by_us "${1}/${PLAY_STAMP}" || return 0
  head -c 64 "${1}/${PLAY_STAMP}" | tr -cd '0-9a-f'
}
play_build_src_fp() {   # ORW-498: the SOURCE fingerprint kept beside the stamp (no install recipe in it), under the same trust rule; "" for a build without one
  [[ -n "$(play_build_fp "$1")" && -f "${1}/${PLAY_STAMP}.src" ]] || return 0
  _owned_by_us "${1}/${PLAY_STAMP}.src" || return 0
  head -c 64 "${1}/${PLAY_STAMP}.src" | tr -cd '0-9a-f'
}
# Copy a finished /play build to dist.next. dist.next must not exist when the copy starts (removed, then
# checked), so a leftover — or anything planted there — is never merged into or nested under. A build is plain
# files and directories only: one with a symlink, device or FIFO in it is refused, and the copy belongs to root
# like the rest of the code tree (the build account's ownership is not kept).
_stage_play_build() {
  rm -rf "$PLAY_NEXT"
  [[ ! -e "$PLAY_NEXT" && ! -L "$PLAY_NEXT" ]] || return 1
  if [[ -n "$(find "$1" ! -type f ! -type d -print -quit 2>/dev/null)" ]]; then
    echo "WARN: the /play build contains something other than files and directories — refusing it"
    return 1
  fi
  cp -RT --preserve=mode,timestamps "$1" "$PLAY_NEXT" && return 0
  rm -rf "$PLAY_NEXT"
  return 1
}
# Who runs the /play build: never root. Building /play runs its dependencies' code (tsc, vite, plugins), so as root
# it runs as an unprivileged account (ORWELL_PLAY_BUILD_USER, default `nobody`) that can neither write the code tree
# nor read the service user's data/.env, in a clean environment (nothing of this script's environment reaches it),
# with its own npm cache (ORWELL_PLAY_NPM_CACHE). Root takes the output back before reading it, so nothing the build
# left running can change it afterwards. If privileges cannot be dropped, /play is not built at all.
# >>> install-recipe (ORW-1597: part of the install record — see install_recipe_fp)
ORWELL_PLAY_BUILD_USER="${ORWELL_PLAY_BUILD_USER:-nobody}"
ORWELL_PLAY_NPM_CACHE="${ORWELL_PLAY_NPM_CACHE:-/var/cache/orwell/play-npm}"
_PLAY_BUILD_CMD='cd "$1" && npm ci --prefer-offline --ignore-scripts --no-audit --no-fund && npm run build'
_play_run_build() {   # $1 = the exported frontend/web dir, inside $PLAY_TMP
  local u="$ORWELL_PLAY_BUILD_USER" g rc=0
  if [[ "$(id -u)" -ne 0 ]]; then
    lowprio bash -c "$_PLAY_BUILD_CMD" _ "$1"
    return
  fi
  if ! command -v runuser >/dev/null 2>&1 || ! id "$u" >/dev/null 2>&1 || [[ "$u" == root ]]; then
    echo "WARN: no way to drop privileges for the /play build (runuser or the '${u}' account is missing) — not building it as root"
    return 1
  fi
  g="$(id -gn "$u" 2>/dev/null)" || return 1
  install -d -m 755 "${ORWELL_PLAY_NPM_CACHE%/*}" && install -d -m 700 -o "$u" -g "$g" "$ORWELL_PLAY_NPM_CACHE" || return 1
  chown -R "${u}:${g}" "$PLAY_TMP" || return 1
  lowprio runuser -u "$u" -- env -i PATH="$PATH" HOME="$PLAY_TMP" LANG=C.UTF-8 npm_config_cache="$ORWELL_PLAY_NPM_CACHE" \
    npm_config_update_notifier=false ONNXRUNTIME_NODE_INSTALL="${ONNXRUNTIME_NODE_INSTALL:-skip}" \
    bash -c "$_PLAY_BUILD_CMD" _ "$1" || rc=$?
  chown -R -h root:root "$PLAY_TMP" || return 1
  return "$rc"
}
# <<< install-recipe
build_play_app() {
  local fp out
  rm -rf "$PLAY_NEXT"
  [[ -f "${PLAY_DIR}/package.json" ]] || return 0
  fp="$(play_inputs_fp)"
  if _same "$(play_build_fp "$PLAY_DIST")" "$fp"; then
    echo "==> /play unchanged since its last build (frontend/web + frontend/static/js) — not rebuilding it"
    return 0
  fi
  if _same "$(play_build_fp "$PLAY_PREV")" "$fp" && _stage_play_build "$PLAY_PREV"; then
    echo "==> /play: reusing the previous build of these exact inputs"
    return 0
  fi
  if build_artifact_stage_play "$fp"; then
    echo "==> /play: staged from the verified CI build artifact — it goes live when the update commits"
    return 0
  fi
  echo "==> building /play (frontend/web) in a temp dir — a failure here does NOT fail the update"
  if ! PLAY_TMP="$(mktemp -d "${TMPDIR:-/tmp}/orwell-play-build.XXXXXX")"; then
    PLAY_TMP=""
    echo "WARN: /play was NOT built (no temp dir) — it keeps its current build"
    return 0
  fi
  out="${PLAY_TMP}/frontend/web"
  # --ignore-scripts: building /play needs no package install script, so none of its dependencies' scripts run.
  # The build itself (the commit's own `npm run build`) runs unprivileged — see _play_run_build.
  # >>> install-recipe (ORW-1597: part of the install record — see install_recipe_fp)
  if git -C "$APP_DIR" archive --format=tar HEAD frontend/web frontend/static/js | tar -x --no-same-owner -C "$PLAY_TMP" \
     && _play_run_build "$out" \
     && [[ -f "${out}/dist/index.html" && ! -L "${out}/dist" ]] \
     && rm -f "${out}/dist/${PLAY_STAMP}" \
     && printf '%s\n' "$fp" > "${out}/dist/${PLAY_STAMP}" \
     && printf '%s\n' "$(play_source_fp)" > "${out}/dist/${PLAY_STAMP}.src" \
     && _stage_play_build "${out}/dist"; then
    echo "==> /play built — it goes live when the update commits"
  else
    rm -rf "$PLAY_NEXT"
    echo "WARN: the /play build FAILED (see above) — the update continues; /play keeps its current build (or its 503 'not built yet' page). The classic UI is unaffected."
  fi
  # <<< install-recipe
  rm -rf "$PLAY_TMP"
  PLAY_TMP=""
  return 0
}
# Put the staged /play build live: two renames on one filesystem (dist -> dist.prev, dist.next -> dist), so
# /play keeps answering from the old build right up to the swap. Never fails the update.
swap_play_app() {
  [[ -d "$PLAY_NEXT" ]] || return 0
  rm -rf "$PLAY_PREV"
  if [[ -e "$PLAY_DIST" || -L "$PLAY_DIST" ]] && ! mv -T "$PLAY_DIST" "$PLAY_PREV"; then
    echo "WARN: could not move the current /play build aside — it stays live (the new build is left in ${PLAY_NEXT})"
    return 0
  fi
  if mv -T "$PLAY_NEXT" "$PLAY_DIST"; then
    echo "==> /play: the new build is live (the previous one is kept as ${PLAY_PREV})"
  else
    echo "WARN: could not put the new /play build live — putting the previous one back"
    if [[ -d "$PLAY_PREV" ]]; then mv -T "$PLAY_PREV" "$PLAY_DIST" || true; fi
  fi
  return 0
}
# --rollback: /play follows only when a build of that commit's inputs is still on disk (offline, no rebuild).
play_follow_rollback() {
  local fp
  [[ -f "${PLAY_DIR}/package.json" ]] || return 0
  fp="$(play_source_fp)"   # ORW-498: source only; a build stamped by an older updater (no .src file) matches on its full fingerprint instead
  _play_src_match() { _same "$(play_build_src_fp "$1")" "$fp" || _same "$(play_build_fp "$1")" "$(play_inputs_fp)"; }
  if _play_src_match "$PLAY_DIST"; then return 0; fi
  if _play_src_match "$PLAY_PREV" && _stage_play_build "$PLAY_PREV"; then
    swap_play_app
    return 0
  fi
  echo "NOTE: no /play build of this commit is on disk — /play keeps its current build until the next update rebuilds it."
}

# ── ORW-1700 — the CI build artifact, SHADOW MODE ───────────────────────────────────────────────────────
# CI builds the engine bundle and the /play build of every commit on main, packs them (ci/pack_build_artifact.py:
# orwell-build-<sha>.tar.gz with a MANIFEST.json) and attests them. A later slice installs that artifact instead of
# building on this box; this one only PROVES it: it fetches and verifies the artifact for the target, the box still builds
# exactly as before, and afterwards the box's build is compared with the artifact's, byte for byte. It never fails an
# update and never changes what is built or installed. One log line says how it went:
#   ==> build artifact: verified and byte-identical | verified, differs: <names> | not used (<short reason>)
# Used only when: it was uploaded by a run in this repository (not a fork) on main at this exact commit, that run is a `push`
# of .github/workflows/ci.yml, and its build-artifact job succeeded (the whole run's conclusion is not judged: jobs outside
# ci-gate may fail it). Any other artifact of that name is skipped, never alerted on. Verified means ALL of: the API's digest
# equals the sha256 of the download; the tarball's own checksum file matches; it holds plain
# files and directories only, with safe relative names (extracted with --no-same-owner, as _stage_play_build copies);
# MANIFEST.json names this commit and every file's sha256 matches; and, after the reset, the manifest's tree and the
# engine / play inputs equal what git on this box says for HEAD. The token reaches curl on stdin only (ci_gate_api's way).
# A token without the "Actions: read" scope gets HTTP 403/404 on the download: not used, no alert. An ALERT (the updater's
# alert line + update_defer_alert hook) goes out only when a verified fetch has worked on this box before
# (ORWELL_ARTIFACT_STATE_DIR/build-artifact-verified) and this artifact now FAILS verification.
# ORWELL_UPDATE_ARTIFACT_SHADOW=0 turns it off (default on: about 1.5 MB per update, downloaded at the lowest priority).
ART_DIR=""; ART_TMP=""; ART_SHA=""; ART_USE=0; ART_ENGINE_USED=0; ART_PLAY_USED=0
_ART_PY='
import hashlib, json, os, re, subprocess, sys, tarfile, zipfile
mode, args = sys.argv[1], sys.argv[2:]
def bad(why):
    print(why); sys.exit(2)
def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()
def safe(n):
    return n and not n.startswith("/") and "\\" not in n and all(p not in ("", ".", "..") for p in n.rstrip("/").split("/"))
def unsnappy(b, cap):
    # ORW-1769: the Snappy block format (what a GitHub attestation bundle_url serves), stdlib only: a varint length, then literals and back-copies.
    # Anything off (a length past the cap, a copy before the start, a short or long result) raises.
    n, sh, i = 0, 0, 0
    while True:
        if i >= len(b) or sh > 28:
            raise ValueError("snappy length")
        x = b[i]; i += 1
        n |= (x & 0x7f) << sh; sh += 7
        if not x & 0x80:
            break
    if n > cap:
        raise ValueError("snappy too large")
    out = bytearray()
    while i < len(b):
        t = b[i]; i += 1
        k = t & 3
        if k == 0:
            ln = t >> 2
            if ln >= 60:
                m = ln - 59
                if i + m > len(b):
                    raise ValueError("snappy literal")
                ln = int.from_bytes(b[i:i + m], "little"); i += m
            ln += 1
            if i + ln > len(b):
                raise ValueError("snappy literal")
            out += b[i:i + ln]; i += ln
        else:
            w = (0, 1, 2, 4)[k]
            if i + w > len(b):
                raise ValueError("snappy copy")
            if k == 1:
                ln, off = ((t >> 2) & 7) + 4, ((t >> 5) << 8) | b[i]
            else:
                ln, off = (t >> 2) + 1, int.from_bytes(b[i:i + w], "little")
            i += w
            if off == 0 or off > len(out):
                raise ValueError("snappy offset")
            if off >= ln:
                s = len(out) - off
                out += out[s:s + ln]
            else:
                for _ in range(ln):
                    out.append(out[-off])
        if len(out) > n:
            raise ValueError("snappy overrun")
    if len(out) != n:
        raise ValueError("snappy short")
    return bytes(out)
if mode == "pick":
    # ORW-1700: only artifacts of a run in THIS repository (not a fork) on main at the target commit are candidates, newest first.
    # Any run can upload an artifact named orwell-build-<sha> (a pull request, a fork); a newer one of those must not hide the real one.
    want, sha = args
    def ours(a):
        wr = a.get("workflow_run") or {}
        return (a.get("name") == want and not a.get("expired") and wr.get("head_sha") == sha and wr.get("head_branch") == "main"
                and wr.get("repository_id") is not None and wr.get("repository_id") == wr.get("head_repository_id"))
    arts = sorted((a for a in (json.load(sys.stdin).get("artifacts") or []) if ours(a)),
                  key=lambda a: (a.get("created_at") or "", a.get("id") or 0), reverse=True)
    if not arts:
        sys.exit(1)
    for a in arts[:5]:
        print(a.get("id") or "", (a.get("digest") or "none"), (a.get("workflow_run") or {}).get("id") or "")
elif mode == "run":
    # The run that made it: a push of .github/workflows/ci.yml on main at the target. The conclusion of the whole run is not judged: jobs outside
    # ci-gate (the non-blocking a11y matrix, the artifact and attest jobs, record-proof) can fail a run whose ci-gate the updater has seen green.
    r = json.load(sys.stdin)
    for key, want in (("head_sha", args[0]), ("head_branch", "main"), ("event", "push")):
        if r.get(key) != want:
            bad("its CI run has %s %s" % (key, "the wrong value" if key == "head_sha" else repr(str(r.get(key))[:40])))
    if (r.get("path") or "").split("@")[0] != ".github/workflows/ci.yml":
        bad("it was not built by .github/workflows/ci.yml")
elif mode == "jobs":
    # The job that built the artifact must have succeeded (a failed or unfinished one: not used, nothing to verify).
    jobs = [j for j in (json.load(sys.stdin).get("jobs") or []) if j.get("name") == "build-artifact"]
    if not jobs:
        bad("its CI run has no build-artifact job")
    j = max(jobs, key=lambda j: (j.get("run_attempt") or 0, j.get("id") or 0))
    if j.get("status") != "completed":
        bad("its build-artifact job has not finished")
    if j.get("conclusion") != "success":
        bad("its build-artifact job did not succeed (%s)" % str(j.get("conclusion"))[:20])
elif mode == "zip":
    zp, out, want = args
    tgz = "orwell-build-%s.tar.gz" % want
    try:
        z = zipfile.ZipFile(zp)
    except zipfile.BadZipFile:
        bad("the download is not a zip")
    names = sorted(i.filename for i in z.infolist())
    if names != sorted([tgz, tgz + ".sha256"]):
        bad("the download holds other files than the tarball and its checksum")
    for n in names:
        if z.getinfo(n).file_size > 64 << 20:
            bad("a file in the download is too large")
        with z.open(n) as src, open(os.path.join(out, n), "wb") as dst:
            dst.write(src.read())
    if open(os.path.join(out, tgz + ".sha256")).read().split()[:1] != [sha(os.path.join(out, tgz))]:
        bad("the tarball does not match its checksum file")
    try:
        t = tarfile.open(os.path.join(out, tgz), "r:gz")
        members = t.getmembers()
    except (tarfile.TarError, OSError, EOFError):
        bad("the tarball cannot be read")
    for m in members:
        if not (m.isreg() or m.isdir()):
            bad("the tarball holds a link, device or FIFO")
        if not safe(m.name):
            bad("the tarball holds an absolute or .. path")
elif mode == "runid":
    # ORW-1700: the newest push run of ci.yml on main at the target (the run whose build job may still be making the release asset).
    want = args[0]
    runs = [r for r in (json.load(sys.stdin).get("workflow_runs") or []) if r.get("head_sha") == want and r.get("head_branch") == "main"
            and r.get("event") == "push" and (r.get("path") or "").split("@")[0] == ".github/workflows/ci.yml"]
    if not runs:
        sys.exit(1)
    print(max(runs, key=lambda r: (r.get("run_number") or 0, r.get("id") or 0)).get("id") or "")
elif mode == "wait":
    # Is the release asset still to come? Yes (exit 0; 2 = unreadable, unknown) while the build job is not finished or has succeeded and the publish job has not finished.
    try:
        jobs = json.load(sys.stdin).get("jobs") or []
        jobs = [j for j in jobs if isinstance(j, dict)]
    except Exception:
        sys.exit(2)   # unreadable or an unexpected shape: unknown, never "finished"
    def last(n):
        c = [j for j in jobs if j.get("name") == n]
        return max(c, key=lambda j: (j.get("run_attempt") or 0, j.get("id") or 0)) if c else None
    b, pub = last("build-artifact"), last("publish-build-release")
    if b is None or b.get("status") != "completed":
        sys.exit(0)
    if b.get("conclusion") != "success":
        sys.exit(1)
    sys.exit(1 if pub is not None and pub.get("status") == "completed" else 0)
elif mode == "provrel":
    # ORW-1728: the release that serves the tarball, read with NO token. Its asset of this name must have been uploaded by the CI bot (a hand
    # upload by anyone who can edit releases shows their own login), and the digest GitHub records for it must be the one downloaded.
    # Exit 0 ok; 2 + a code: a provenance failure; 3 + a code: the answer is unreadable (no judgement made).
    name, hexd = args
    try:
        rel = json.load(sys.stdin)
    except Exception:
        print("prov-release-unreadable"); sys.exit(3)
    assets = [a for a in (rel.get("assets") or []) if isinstance(a, dict) and a.get("name") == name] if isinstance(rel, dict) else []
    if len(assets) != 1:
        bad("prov-asset-missing")
    a = assets[0]
    up = a.get("uploader") or {}
    if up.get("login") != "github-actions[bot]" or up.get("type") != "Bot":
        bad("prov-uploader-not-ci")
    if a.get("digest") is not None and a.get("digest") != "sha256:" + hexd:
        bad("prov-asset-digest-mismatch")
elif mode == "provatt":
    # ORW-1728: the build-provenance attestations GitHub holds for this digest, read with NO token. One must state that the repository
    # .github/workflows/ci.yml, on refs/heads/main, at the target commit, built exactly this tarball, and its signing certificate must name the
    # same workflow and commit. LIMIT (stated in deploy/README.md): this checks what the bundle CLAIMS; it does not verify the Sigstore
    # signature chain (no verifier on the box). It stops a tarball swapped by hand; it does not stop a forged bundle.
    import base64
    name, hexd, sha, repo = args[:4]
    bdir = args[4] if len(args) > 4 else ""   # ORW-1769: the folder of linked bundles the shell fetched (bundle-<index>.bin), on the second read only
    try:
        atts = json.load(sys.stdin).get("attestations")
    except Exception:
        print("prov-attestation-unreadable"); sys.exit(3)
    if not isinstance(atts, list) or not atts:
        bad("prov-no-attestation")
    # GitHub names are case-insensitive, and the repository string here comes from the git remote URL of the box, so it is compared without case
    # (a clone URL in other casing must not read as a foreign workflow and raise a false alert).
    url = ("https://github.com/" + repo).lower()
    # The certificate is read with a small DER walk (ORW-1776; a byte search broke prod once, ORW-1728 12-20): Certificate > tbsCertificate >
    # [3] extensions. Its subjectAltName URI must equal this workflow exactly (only the repository part ignores case), and its Fulcio source
    # repository digest (OID 1.3.6.1.4.1.57264.1.13) must equal the commit. A certificate that does not parse is read and failed (an alert).
    wf_want = url + "/.github/workflows/ci.yml@refs/heads/main"
    def der_tlv(b, i):
        t, n, j = b[i], b[i + 1], i + 2
        if n & 0x80:
            k = n & 0x7f
            if not 1 <= k <= 3:
                raise ValueError("der length")
            n, j = int.from_bytes(b[j:j + k], "big"), j + k
        if j + n > len(b):
            raise ValueError("der overrun")
        return t, j, j + n
    def der_kids(b, s, e):
        out, i = [], s
        while i < e:
            t, cs, ce = der_tlv(b, i)
            out.append((t, cs, ce)); i = ce
        if i != e:
            raise ValueError("der overrun")
        return out
    def der_oid(v):
        if not v:
            raise ValueError("der oid")
        a, n = [str(v[0] // 40), str(v[0] % 40)], 0
        for x in v[1:]:
            n = (n << 7) | (x & 0x7f)
            if not x & 0x80:
                a.append(str(n)); n = 0
        return ".".join(a)
    def cert_ids(der):
        t, s, e = der_tlv(der, 0)
        if t != 0x30 or e != len(der):
            raise ValueError("not a certificate")
        top = der_kids(der, s, e)
        tbs = der_kids(der, top[0][1], top[0][2]) if top and top[0][0] == 0x30 else []
        exts = [k for k in tbs if k[0] == 0xa3]
        if len(exts) != 1:
            raise ValueError("no extensions")
        uris, digest = [], None
        for _t, a, z in der_kids(der, *der_kids(der, exts[0][1], exts[0][2])[0][1:]):
            p = der_kids(der, a, z)
            oid, v = der_oid(der[p[0][1]:p[0][2]]), der[p[-1][1]:p[-1][2]]
            if oid == "2.5.29.17":
                _t2, s2, e2 = der_tlv(v, 0)
                uris += [v[s3:e3].decode("ascii") for t3, s3, e3 in der_kids(v, s2, e2) if t3 == 0x86]
            elif oid == "1.3.6.1.4.1.57264.1.13":
                t2, s2, e2 = der_tlv(v, 0)
                if t2 == 0x0c:
                    digest = v[s2:e2].decode("utf-8")
        return uris, digest
    def cert_holds(der):
        try:
            uris, digest = cert_ids(der)
        except Exception:
            return False
        n = len(url)
        return digest == sha and any(len(u) == len(wf_want) and u[:n].lower() == url and u[n:] == wf_want[n:] for u in uris)
    worst = "prov-subject-mismatch"
    # An entry this reader cannot read (no inline bundle: only a bundle_url, a missing bundle, a shape it does not know) may be the one that holds, so
    # with any such entry and none that holds there is no judgement: exit 3, no alert. The artifact is still NOT used (the box builds from source), so
    # no alert never means a tarball is trusted. A malformed INLINE bundle (a dsseEnvelope it cannot decode) is read and failed, as before #4758.
    unread = False
    for idx, at in enumerate(atts):
        try:
            b = at.get("bundle") if isinstance(at, dict) else None
            if not (isinstance(b, dict) and "dsseEnvelope" in b) and bdir and isinstance(at, dict) and isinstance(at.get("bundle_url"), str):
                # ORW-1769: a link-only entry whose bundle the shell fetched: GitHub serves it Snappy-compressed. A bundle that did not come or does not
                # decode stays unread (no judgement); one that decodes is checked exactly like an inline one.
                try:
                    with open(os.path.join(bdir, "bundle-%d.bin" % idx), "rb") as fh:
                        b = json.loads(unsnappy(fh.read(4194305), 16 * 1024 * 1024))
                except Exception:
                    b = None
            if not (isinstance(b, dict) and "dsseEnvelope" in b):
                unread = True; continue
            st = json.loads(base64.b64decode(b["dsseEnvelope"]["payload"]))
            subj = st.get("subject") or []
            if st.get("predicateType") != "https://slsa.dev/provenance/v1" or not any(
                    s.get("name") == name and (s.get("digest") or {}).get("sha256") == hexd for s in subj):
                continue
            bd = (st.get("predicate") or {}).get("buildDefinition") or {}
            w = (bd.get("externalParameters") or {}).get("workflow") or {}
            if (str(w.get("repository") or "").lower(), w.get("path"), w.get("ref")) != (url, ".github/workflows/ci.yml", "refs/heads/main"):
                worst = "prov-workflow-mismatch"; continue
            if not any((d.get("digest") or {}).get("gitCommit") == sha for d in (bd.get("resolvedDependencies") or [])):
                worst = "prov-commit-mismatch"; continue
            vm = b.get("verificationMaterial") or {}
            raw = (vm.get("certificate") or {}).get("rawBytes") or (((vm.get("x509CertificateChain") or {}).get("certificates") or [{}])[0]).get("rawBytes")
            der = base64.b64decode(raw or "")
            if not cert_holds(der):
                worst = "prov-cert-mismatch"; continue
            sys.exit(0)
        except SystemExit:
            raise
        except Exception:
            continue   # a malformed inline bundle counts as failed (worst stands), as before
    if unread:
        print("prov-attestation-unreadable"); sys.exit(3)
    bad(worst)
elif mode == "provlinks":
    # ORW-1769: the link-only entries of an attestations answer, one "<index> <url>" line each, https only, at most two (each fetch has the same
    # hard limit as the API reads, so two keep the update inside its time budget). Prints nothing for an answer it cannot read.
    try:
        atts = json.load(sys.stdin).get("attestations")
    except Exception:
        sys.exit(0)
    n = 0
    for idx, at in enumerate(atts if isinstance(atts, list) else []):
        b = at.get("bundle") if isinstance(at, dict) else None
        u = at.get("bundle_url") if isinstance(at, dict) else None
        if isinstance(b, dict) and "dsseEnvelope" in b:
            continue
        if not (isinstance(u, str) and u.startswith("https://") and len(u) < 4096 and not any(c.isspace() or ord(c) < 33 or ord(c) > 126 for c in u)):
            continue
        # only the storage GitHub serves attestation bundles from (seen on a real release: Azure blob storage) or GitHub itself; any other host is
        # never fetched from the box and stays unread (no judgement, as before ORW-1769)
        from urllib.parse import urlsplit
        try:
            host, port = (urlsplit(u).hostname or "").lower(), urlsplit(u).port
        except ValueError:
            continue
        if port not in (None, 443) or not any(host == h or host.endswith("." + h) for h in ("blob.core.windows.net", "github.com", "githubusercontent.com")):
            continue
        print(idx, u); n += 1
        if n == 2:
            break
elif mode == "tgz":
    # ORW-1700: the release-asset form: the tarball and its .sha256 file, downloaded as they are (no zip around them).
    tp, sp, want = args
    if os.path.basename(tp) != "orwell-build-%s.tar.gz" % want:
        bad("the download is not the tarball of this commit")
    if os.path.getsize(tp) > 64 << 20:
        bad("a file in the download is too large")
    try:
        listed = open(sp).read().split()
    except OSError:
        bad("the checksum file is unreadable")
    if listed[:1] != [sha(tp)]:
        bad("the tarball does not match its checksum file")
    try:
        members = tarfile.open(tp, "r:gz").getmembers()
    except (tarfile.TarError, OSError, EOFError):
        bad("the tarball cannot be read")
    for m in members:
        if not (m.isreg() or m.isdir()):
            bad("the tarball holds a link, device or FIFO")
        if not safe(m.name):
            bad("the tarball holds an absolute or .. path")
elif mode == "files":
    d, want = args
    try:
        man = json.load(open(os.path.join(d, "MANIFEST.json")))
    except (OSError, ValueError):
        bad("no readable MANIFEST.json")
    if man.get("schema") != 1:
        bad("the manifest is not schema 1")
    if man.get("commit") != want:
        bad("the manifest names another commit")
    on_disk = set()
    for root, dirs, files in os.walk(d):
        for f in files:
            p = os.path.join(root, f)
            if os.path.islink(p) or not os.path.isfile(p):
                bad("the tarball unpacked to something other than plain files")
            on_disk.add(os.path.relpath(p, d))
    listed = man.get("files") if isinstance(man.get("files"), dict) else {}
    if on_disk - {"MANIFEST.json"} != set(listed):
        bad("the files do not match the manifest")
    for n, e in listed.items():
        if not isinstance(e, dict) or e.get("sha256") != sha(os.path.join(d, n)):
            bad("a file does not match its manifest checksum")
    if not {"engine/dist/main.js", "engine/dist/embedWorker.js"} <= set(listed):
        bad("the engine bundle is missing")
elif mode == "inputs":
    d, app = args
    man = json.load(open(os.path.join(d, "MANIFEST.json")))
    git = lambda *a: subprocess.run(["git", "-C", app, *a], capture_output=True, text=True).stdout.strip()
    if man.get("tree") != git("rev-parse", "HEAD^{tree}"):
        bad("the manifest tree is not this checkout")
    eng = (man.get("inputs") or {}).get("engine") or {}
    try:
        rx = re.compile(eng.get("not_inputs") or "")
    except re.error:
        bad("the manifest engine-input filter is unreadable")
    have = [l for l in git("ls-tree", "HEAD").splitlines() if not rx.search(l.split("\t", 1)[1])]
    if not eng.get("not_inputs") or eng.get("entries") != have:
        bad("the manifest engine inputs are not this checkout")
    for p, oid in ((man.get("inputs") or {}).get("play") or {}).items():
        if (oid or "") != git("rev-parse", "--verify", "--quiet", "HEAD:" + p):
            bad("the manifest /play inputs are not this checkout")
elif mode == "compare":
    d, app, play = args
    man = json.load(open(os.path.join(d, "MANIFEST.json")))["files"]
    diff = [n for n in ("engine/dist/main.js", "engine/dist/embedWorker.js")
            if not os.path.isfile(os.path.join(app, "dist", n.split("/")[-1])) or sha(os.path.join(app, "dist", n.split("/")[-1])) != man[n]["sha256"]]
    note = ""
    art_play = {n[len("play/dist/"):]: e["sha256"] for n, e in man.items() if n.startswith("play/dist/")}
    if play:
        box = {}
        for root, dirs, files in os.walk(play):
            for f in files:
                rel = os.path.relpath(os.path.join(root, f), play)
                if not rel.startswith(".orwell-web-inputs"):
                    box[rel] = sha(os.path.join(root, f))
        diff += ["play/dist/" + n for n in sorted(set(box) | set(art_play)) if box.get(n) != art_play.get(n)]
    elif art_play:
        note = " (/play not compared: no box build of this commit)"
    if diff:
        print("verified, differs: " + ", ".join(diff[:8]) + (" and %d more" % (len(diff) - 8) if len(diff) > 8 else "") + note)
    else:
        print("verified and byte-identical" + note)
'
build_artifact_state_file() { printf '%s/build-artifact-verified' "${ORWELL_ARTIFACT_STATE_DIR:-/var/lib/orwell}"; }
# The one "not used" line (and, for a verification failure on a box that has verified artifacts before, the alert).
build_artifact_not_used() {   # $1 short reason · $2 1 = the artifact FAILED verification
  local msg
  if [[ -n "$ART_TMP" ]]; then rm -rf "$ART_TMP"; fi
  ART_TMP=""; ART_DIR=""; ART_USE=0
  echo "==> build artifact: not used ($1)"
  if [[ "${2:-0}" == 1 && -f "$(build_artifact_state_file)" ]]; then
    msg="ALERT: the CI build artifact for ${ART_SHA:0:12} FAILED verification ($1), although earlier updates verified theirs. This update built on the box as usual and does not use it (ORW-1700)."
    echo "==> ${msg}"
    type update_defer_alert >/dev/null 2>&1 && update_defer_alert "$msg"
  fi
  return 0
}
# GET a URL to a file with the deploy token on curl's stdin (never argv). Prints the HTTP code; returns curl's status.
_art_download() {   # $1 url · $2 output file
  local tok="${GIT_TOKEN:-}"
  [[ -n "$tok" ]] || tok="$(sed -n 's/^GIT_TOKEN=//p' "${APP_DIR}/data/.env" 2>/dev/null | tail -1)"
  { [[ -z "$tok" ]] || printf 'header = "Authorization: Bearer %s"\n' "$tok"; } | lowprio curl -sS -K - -L --max-time "${ORWELL_ARTIFACT_TIMEOUT:-180}" \
    --max-filesize 67108864 -o "$2" -w '%{http_code}' -H 'X-GitHub-Api-Version: 2022-11-28' "$1" 2>/dev/null
}
# ORW-1700: GET a public URL to a file, with no token at all (a release asset of the public repository needs none). Prints the HTTP code.
_art_download_public() {   # $1 url · $2 output file
  lowprio curl -sS -L --max-time "${ORWELL_ARTIFACT_TIMEOUT:-180}" --max-filesize 67108864 -o "$2" -w '%{http_code}' "$1" 2>/dev/null
}
# ORW-1700: the artifact as a RELEASE asset (tag build-<sha40>: the tarball and its .sha256, published by CI for every commit on main).
# A commit that has no release YET is waited for while its CI build or publish job is still running (the update is requested within seconds of
# the merge, the asset appears a few minutes later): every ORWELL_ARTIFACT_POLL_SECONDS (20), for at most ORWELL_ARTIFACT_WAIT_SECONDS (900).
# Returns 1 when the commit has no release (nothing printed: the caller tries the Actions artifact next), 0 when it dealt with it: ART_DIR set
# when the tarball verified (its checksum file, plain files with safe names, MANIFEST.json for this commit, every file's sha256), else the one
# "not used" line (an alert for a checksum or manifest failure on a box that verified before).
# ORW-1700: is this commit's CI build or publish job still to finish (so a missing release asset is "not yet", not "never")? Four answers, never one "no" for any doubt:
#   0 = still to come (the build is queued or running, or the publish has not finished)
#   1 = finished with no asset coming (a failed build, a finished publish)
#   2 = unknown (the CI API refused or failed, the run is not listed yet: it is created seconds after the merge); the wait goes on for a bounded grace
#   3 = the anonymous API limit (60 an hour) is spent: it says nothing about the build, so the wait keeps polling the free asset URL for its whole bound
# The wait goes on while it is 0. An unknown answer used to end the wait and send the updater to the Actions-zip fallback, which needs a token, while the build was still running.
# The first read comes only after ORWELL_ARTIFACT_FIRST_STATE_READ (120) seconds of 404, so a build that failed early is noticed then, not at once: the price of two fewer API calls per update.
_art_build_state() {
  local repo body rid rc
  repo="$(ci_gate_repo)"
  body="$(ci_gate_api "/repos/${repo}/actions/runs?head_sha=${ART_SHA}&event=push&per_page=100")" || { [[ "$body" == *"rate limit is exhausted"* ]] && return 3; return 2; }
  rid="$(printf '%s' "$body" | python3 -I -c "$_ART_PY" runid "$ART_SHA" 2>/dev/null)" && [[ "$rid" =~ ^[0-9]+$ ]] || return 2
  body="$(ci_gate_api "/repos/${repo}/actions/runs/${rid}/jobs?filter=latest&per_page=100")" || { [[ "$body" == *"rate limit is exhausted"* ]] && return 3; return 2; }
  printf '%s' "$body" | python3 -I -c "$_ART_PY" wait 2>/dev/null; rc=$?   # wait: 0 still to come, 1 finished with no asset coming, anything else (2, a crash) unknown
  case "$rc" in 0) return 0 ;; 1) return 1 ;; *) return 2 ;; esac
}
build_artifact_fetch_release() {
  local repo base name code rc=0 why waited=0 max step announced=0
  API_PHASE=wait
  max="${ORWELL_ARTIFACT_WAIT_SECONDS:-900}"; step="${ORWELL_ARTIFACT_POLL_SECONDS:-20}"
  [[ "$max" =~ ^[0-9]+$ ]] || max=900
  [[ "$step" =~ ^[0-9]+$ && "$step" -ge 1 ]] || step=20
  repo="$(ci_gate_repo)"
  base="${ORWELL_RELEASE_BASE:-https://github.com}/${repo}/releases/download/build-${ART_SHA}"
  name="orwell-build-${ART_SHA}.tar.gz"
  ART_TMP="$(mktemp -d "${APP_DIR}/.orwell-artifact.XXXXXX" 2>/dev/null)" || { ART_TMP=""; return 1; }
  chmod 700 "$ART_TMP" || true
  mkdir -p "${ART_TMP}/pkg" "${ART_TMP}/x"
  code="$(_art_download_public "${base}/${name}" "${ART_TMP}/pkg/${name}")" || rc=$?
  if [[ $rc -eq 28 ]]; then build_artifact_not_used "the release download timed out"; return 0; fi
  # The asset is polled every $step s; the CI state is read at most ORWELL_ARTIFACT_STATE_READS_MAX (10) times, first after $first s, then at gaps of $recheck doubling to 4x (each read is two anonymous API calls), and carried between reads. After the cap the last state is carried (a build that fails later is noticed only when the wait ends); the defaults never reach the cap in a 15-minute wait.
  local recheck="${ORWELL_ARTIFACT_STATE_RECHECK:-60}" grace="${ORWELL_ARTIFACT_UNKNOWN_SECONDS:-60}" first="${ORWELL_ARTIFACT_FIRST_STATE_READ:-120}" last=-1 unknown_since=-1 st=0 reads=0 gap maxreads="${ORWELL_ARTIFACT_STATE_READS_MAX:-10}"
  [[ "$maxreads" =~ ^[0-9]{1,3}$ ]] && maxreads=$((10#$maxreads)) || maxreads=10
  [[ "$first" =~ ^[0-9]+$ ]] || first=120
  [[ "$recheck" =~ ^[0-9]+$ && "$recheck" -ge 1 ]] || recheck=60
  gap=$recheck   # the gap between state reads doubles after each read (capped at 4x) and the reads stop at $maxreads (a safety cap): a prod wait once made 52 calls
  [[ "$grace" =~ ^[0-9]+$ ]] || grace=60
  while [[ $rc -eq 0 && "$code" == 404 && $waited -lt $max ]]; do
    if [[ $reads -lt $maxreads && $waited -ge $first && ( $last -lt 0 || $((waited - last)) -ge $gap ) ]]; then   # the asset URL is free: the CI state (API calls) is read only after $first s of 404
      st=0; _art_build_state || st=$?
      last=$waited; reads=$((reads + 1))
      gap=$((gap * 2)); [[ $gap -le $((recheck * 4)) ]] || gap=$((recheck * 4))   # the NEXT gap: reads at 120, 180, 300, 540, 780 s with the defaults (5 reads in a 15-minute wait)
      if [[ $st -eq 2 ]]; then [[ $unknown_since -ge 0 ]] || unknown_since=$waited; else unknown_since=-1; fi   # 3 = the API limit is spent: it says nothing about the build, keep polling the free URL for the whole wait
    fi
    [[ $st -eq 1 ]] && break                                                  # the build is finished and no asset came: the Actions artifact is next
    [[ $st -eq 2 && $((waited - unknown_since)) -ge $grace ]] && break      # the state stayed unknown past the grace: stop waiting
    if [[ $announced -eq 0 ]]; then
      echo "==> waiting for the CI build of ${ART_SHA:0:12} to publish its artifact (up to $((max / 60)) min, checking every ${step} s); the box builds if it does not"
      announced=1
    fi
    sleep "$step"; waited=$((waited + step)); rc=0
    code="$(_art_download_public "${base}/${name}" "${ART_TMP}/pkg/${name}")" || rc=$?
  done
  if [[ $rc -eq 0 && "$code" == 404 ]]; then rm -rf "$ART_TMP"; ART_TMP=""; return 1; fi
  if [[ $rc -eq 28 ]]; then build_artifact_not_used "the release download timed out"; return 0; fi
  if [[ $rc -ne 0 || "$code" != 200 ]]; then build_artifact_not_used "the release download failed (HTTP ${code:-none}, curl ${rc})"; return 0; fi
  rc=0
  code="$(_art_download_public "${base}/${name}.sha256" "${ART_TMP}/pkg/${name}.sha256")" || rc=$?
  if [[ $rc -ne 0 || "$code" != 200 ]]; then build_artifact_not_used "the release has no checksum file (HTTP ${code:-none}, curl ${rc})"; return 0; fi
  why="$(lowprio python3 -I -c "$_ART_PY" tgz "${ART_TMP}/pkg/${name}" "${ART_TMP}/pkg/${name}.sha256" "$ART_SHA" 2>/dev/null)" \
    || { build_artifact_not_used "${why:-the release download is unreadable}" 1; return 0; }
  rc=0; why="$(_art_provenance "$name" "$(_fp_sum < "${ART_TMP}/pkg/${name}")" "$repo")" || rc=$?
  if [[ $rc -eq 2 ]]; then build_artifact_not_used "provenance ${why}" 1; return 0; fi
  if [[ $rc -ne 0 ]]; then build_artifact_not_used "provenance ${why:-prov-api-error}"; return 0; fi
  lowprio tar -xzf "${ART_TMP}/pkg/${name}" --no-same-owner --no-same-permissions -C "${ART_TMP}/x" 2>/dev/null \
    || { build_artifact_not_used "the tarball does not unpack" 1; return 0; }
  why="$(lowprio python3 -I -c "$_ART_PY" files "${ART_TMP}/x" "$ART_SHA" 2>/dev/null)" \
    || { build_artifact_not_used "${why:-the manifest cannot be checked}" 1; return 0; }
  ART_DIR="${ART_TMP}/x"
  return 0
}
# ORW-1728: who made the release asset. Two public reads with NO token (the repository is public), each with a hard short limit
# (ORWELL_ARTIFACT_PROVENANCE_TIMEOUT, default 10 s; 5 s to connect), so the live-game guard and the artifact wait are not stretched: the
# release's asset must be uploaded by the CI bot with the downloaded digest, and an attestation for that digest must state that ci.yml on
# main at this commit built it (provatt in _ART_PY). Returns 0 when both hold; else prints one code and returns 2 (a provenance failure:
# the caller alerts as for a bad checksum) or 3 (an API error, timeout, rate limit or unreadable answer: no judgement, no alert). Either
# way the caller builds on the box exactly as when there is no artifact. LIMIT: claims only, no Sigstore signature-chain check (see
# deploy/README.md). ORWELL_ARTIFACT_PROVENANCE=0 skips it (the ORW-1700 checks alone).
_art_api_public() {   # $1 url · $2 output file. Prints the HTTP code.
  local t="${ORWELL_ARTIFACT_PROVENANCE_TIMEOUT:-10}"
  [[ "$t" =~ ^[0-9]+$ && "$t" -ge 1 && "$t" -le 60 ]] || t=10
  _api_note
  curl -sS -L --connect-timeout 5 --max-time "$t" --max-filesize 4194304 -o "$2" -w '%{http_code}' \
    -H 'Accept: application/vnd.github+json' -H 'X-GitHub-Api-Version: 2022-11-28' "$1" 2>/dev/null
}
_art_get_public() {   # ORW-1769: $1 an attestation's bundle_url (blob storage, not the GitHub API) · $2 output file. Prints the HTTP code. https only, no redirects.
  local t="${ORWELL_ARTIFACT_PROVENANCE_TIMEOUT:-10}"
  [[ "$t" =~ ^[0-9]+$ && "$t" -ge 1 && "$t" -le 60 ]] || t=10
  curl -sS --proto '=https' --connect-timeout 5 --max-time "$t" --max-filesize 4194304 -o "$2" -w '%{http_code}' "$1" 2>/dev/null
}
_art_provenance() {   # $1 the tarball's file name · $2 its sha256 (hex) · $3 the repository (owner/name)
  local api code rc=0 out why links bdir idx link
  API_PHASE=provenance
  [[ "${ORWELL_ARTIFACT_PROVENANCE:-1}" != 0 ]] || return 0
  api="${ORWELL_CI_API:-https://api.github.com}"
  out="${ART_TMP}/prov.json"
  code="$(_art_api_public "${api}/repos/${3}/releases/tags/build-${ART_SHA}" "$out")" || rc=$?
  if [[ $rc -eq 28 ]]; then echo "prov-timeout"; return 3; fi
  if [[ "$code" == 403 || "$code" == 429 ]]; then echo "prov-rate-limited"; return 3; fi
  if [[ $rc -ne 0 || "$code" != 200 ]]; then echo "prov-api-error"; return 3; fi
  why="$(python3 -I -c "$_ART_PY" provrel "$1" "$2" < "$out" 2>/dev/null)" || { rc=$?; echo "${why:-prov-release-unreadable}"; [[ $rc -eq 2 ]] && return 2; return 3; }
  rc=0
  code="$(_art_api_public "${api}/repos/${3}/attestations/sha256:${2}" "$out")" || rc=$?
  if [[ $rc -eq 28 ]]; then echo "prov-timeout"; return 3; fi
  if [[ "$code" == 403 || "$code" == 429 ]]; then echo "prov-rate-limited"; return 3; fi
  if [[ $rc -eq 0 && "$code" == 404 ]]; then echo "prov-no-attestation"; return 2; fi
  if [[ $rc -ne 0 || "$code" != 200 ]]; then echo "prov-api-error"; return 3; fi
  rc=0
  why="$(python3 -I -c "$_ART_PY" provatt "$1" "$2" "$ART_SHA" "$3" < "$out" 2>/dev/null)" || rc=$?
  # ORW-1769: no judgement from the inline bundles and some entries are served by link only: fetch those bundles (at most two, the same public
  # read with no token and the same hard limit) and read the answer again with them. A link that times out or errors stays unread: no judgement.
  if [[ $rc -eq 3 && "$why" == prov-attestation-unreadable ]]; then
    links="$(python3 -I -c "$_ART_PY" provlinks < "$out" 2>/dev/null)" || links=""
    if [[ -n "$links" ]]; then
      bdir="${ART_TMP}/bundles"
      rm -rf "$bdir"; mkdir -p "$bdir"
      while read -r idx link; do
        [[ "$idx" =~ ^[0-9]+$ && "$link" == https://* ]] || continue
        code="$(_art_get_public "$link" "${bdir}/bundle-${idx}.bin")" && [[ "$code" == 200 ]] || rm -f "${bdir}/bundle-${idx}.bin"
      done <<< "$links"
      rc=0
      why="$(python3 -I -c "$_ART_PY" provatt "$1" "$2" "$ART_SHA" "$3" "$bdir" < "$out" 2>/dev/null)" || rc=$?
    fi
  fi
  if [[ $rc -ne 0 ]]; then echo "${why:-prov-attestation-unreadable}"; [[ $rc -eq 2 ]] && return 2; return 3; fi
  return 0
}
# Before the reset: find, download and verify the artifact of $1 (the target commit). Never fails; sets ART_DIR when verified.
build_artifact_fetch() { _build_artifact_fetch "$@"; _api_calls_summary; return 0; }
_build_artifact_fetch() {
  local repo body id digest run code rc=0 zip out why
  ART_DIR=""; ART_TMP=""; ART_SHA="${1:-}"; ART_USE=0; ART_ENGINE_USED=0; ART_PLAY_USED=0
  if [[ "${ORWELL_UPDATE_ARTIFACT_SHADOW:-1}" == 0 ]]; then echo "==> build artifact: not used (the shadow check is off)"; return 0; fi
  [[ "$ART_SHA" =~ ^[0-9a-f]{40}$ ]] || { build_artifact_not_used "the target is not a full commit sha"; return 0; }
  command -v python3 >/dev/null 2>&1 || { build_artifact_not_used "no python3"; return 0; }
  repo="$(ci_gate_repo)"
  [[ -n "$repo" ]] || { build_artifact_not_used "no repository"; return 0; }
  if build_artifact_fetch_release; then return 0; fi
  API_PHASE=fallback
  body="$(ci_gate_api "/repos/${repo}/actions/artifacts?name=orwell-build-${ART_SHA}&per_page=10")" \
    || { build_artifact_not_used "cannot list the artifacts: ${body#ERR }"; return 0; }
  out="$(printf '%s' "$body" | python3 -I -c "$_ART_PY" pick "orwell-build-${ART_SHA}" "$ART_SHA" 2>/dev/null)" \
    || { build_artifact_not_used "no artifact for this commit"; return 0; }
  # The newest candidate whose run is a push of ci.yml on main. None of these failures is a verification failure (no alert): an artifact
  # from another kind of run is not ours, and a failed or unfinished build-artifact job left nothing to verify.
  id=""; why="no artifact from a push run of ci.yml on main"
  while read -r cid cdigest crun; do
    [[ "$cid" =~ ^[0-9]+$ && "$crun" =~ ^[0-9]+$ ]] || continue
    body="$(ci_gate_api "/repos/${repo}/actions/runs/${crun}")" || { why="cannot read its CI run: ${body#ERR }"; continue; }
    out="$(printf '%s' "$body" | python3 -I -c "$_ART_PY" run "$ART_SHA" 2>/dev/null)" || { why="${out:-its CI run is unreadable}"; continue; }
    id="$cid"; digest="$cdigest"; run="$crun"; break
  done <<<"$out"
  [[ -n "$id" ]] || { build_artifact_not_used "$why"; return 0; }
  body="$(ci_gate_api "/repos/${repo}/actions/runs/${run}/jobs?filter=latest&per_page=100")" \
    || { build_artifact_not_used "cannot read its CI jobs: ${body#ERR }"; return 0; }
  why="$(printf '%s' "$body" | python3 -I -c "$_ART_PY" jobs 2>/dev/null)" \
    || { build_artifact_not_used "${why:-its CI jobs are unreadable}"; return 0; }
  ART_TMP="$(mktemp -d "${APP_DIR}/.orwell-artifact.XXXXXX" 2>/dev/null)" || { ART_TMP=""; build_artifact_not_used "no temp dir"; return 0; }
  chmod 700 "$ART_TMP" || true
  mkdir -p "${ART_TMP}/pkg" "${ART_TMP}/x"
  zip="${ART_TMP}/artifact.zip"
  code="$(_art_download "${ORWELL_CI_API:-https://api.github.com}/repos/${repo}/actions/artifacts/${id}/zip" "$zip")" || rc=$?
  if [[ $rc -eq 28 ]]; then build_artifact_not_used "the download timed out"; return 0; fi
  if [[ "$code" == 401 || "$code" == 403 || "$code" == 404 ]]; then build_artifact_not_used "the deploy token cannot download build artifacts (HTTP ${code})"; return 0; fi
  if [[ $rc -ne 0 || "$code" != 200 ]]; then build_artifact_not_used "the download failed (HTTP ${code:-none}, curl ${rc})"; return 0; fi
  [[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]] || { build_artifact_not_used "the artifact has no sha256 digest" 1; return 0; }
  [[ "$(_fp_sum < "$zip")" == "${digest#sha256:}" ]] || { build_artifact_not_used "the download does not match the artifact digest" 1; return 0; }
  why="$(lowprio python3 -I -c "$_ART_PY" zip "$zip" "${ART_TMP}/pkg" "$ART_SHA" 2>/dev/null)" \
    || { build_artifact_not_used "${why:-the download is unreadable}" 1; return 0; }
  lowprio tar -xzf "${ART_TMP}/pkg/orwell-build-${ART_SHA}.tar.gz" --no-same-owner --no-same-permissions -C "${ART_TMP}/x" 2>/dev/null \
    || { build_artifact_not_used "the tarball does not unpack" 1; return 0; }
  why="$(lowprio python3 -I -c "$_ART_PY" files "${ART_TMP}/x" "$ART_SHA" 2>/dev/null)" \
    || { build_artifact_not_used "${why:-the manifest cannot be checked}" 1; return 0; }
  ART_DIR="${ART_TMP}/x"
  return 0
}
# ORW-1700: after the reset, check the manifest's inputs against HEAD. Only then may the artifact STAND IN for the box's own build
# (ORWELL_UPDATE_ARTIFACT=0 keeps it a shadow check: the box builds as before). Any failure here: not used, the box builds.
build_artifact_check() {
  local why
  [[ -n "$ART_DIR" && "${ORWELL_UPDATE_ARTIFACT:-1}" != 0 ]] || return 0
  why="$(python3 -I -c "$_ART_PY" inputs "$ART_DIR" "$APP_DIR" 2>/dev/null)" \
    || { build_artifact_not_used "${why:-the manifest inputs cannot be checked}" 1; return 0; }
  ART_USE=1
  return 0
}
# The engine from the artifact: the RUNTIME dependencies only (a clean `npm ci --omit=dev`, or none when the tree is already the pruned
# runtime tree of this lockfile) and the two verified bundles in dist/ — no dev chain, no esbuild. Returns 1 (nothing it did needs undoing:
# the caller's own build path follows) when the artifact cannot stand in.
# >>> install-recipe (ORW-1597: part of the install record — see install_recipe_fp)
build_artifact_install_engine() {   # $1 the plan kind (reuse / chain / full)
  local f
  [[ "$ART_USE" == 1 && -d "${ART_DIR}/engine/dist" ]] || return 1
  if [[ "$1" != chain ]]; then
    ENGINE_DIRTY=1
    lowprio npm ci --omit=dev || return 1
  fi
  DIST_DIRTY=1
  rm -f "${APP_DIR}/dist/${DIST_STAMP}"   # a partial dist must never carry a stamp
  mkdir -p "${APP_DIR}/dist" || return 1
  for f in main.js embedWorker.js; do
    cp "${ART_DIR}/engine/dist/${f}" "${APP_DIR}/dist/.${f}.art" && mv -f "${APP_DIR}/dist/.${f}.art" "${APP_DIR}/dist/${f}" || return 1
  done
  stamp_dist || return 1
  ART_ENGINE_USED=1
  return 0
}
# <<< install-recipe
# The /play build from the artifact, staged exactly as the box's own build is (stamped with the inputs fingerprint, copied to dist.next).
build_artifact_stage_play() {   # $1 the inputs fingerprint
  local tmp rc=1
  [[ "$ART_USE" == 1 && -f "${ART_DIR}/play/dist/index.html" && ! -L "${ART_DIR}/play/dist" ]] || return 1
  tmp="$(mktemp -d "${TMPDIR:-/tmp}/orwell-play-art.XXXXXX" 2>/dev/null)" || return 1
  if cp -R "${ART_DIR}/play/dist" "${tmp}/dist" \
     && rm -f "${tmp}/dist/${PLAY_STAMP}" \
     && printf '%s\n' "$1" > "${tmp}/dist/${PLAY_STAMP}" \
     && printf '%s\n' "$(play_source_fp)" > "${tmp}/dist/${PLAY_STAMP}.src" \
     && _stage_play_build "${tmp}/dist"; then
    ART_PLAY_USED=1; rc=0
  fi
  rm -rf "$tmp"
  return $rc
}
# After the box's own build: check the manifest's inputs against HEAD, then compare the box's build with the artifact's.
build_artifact_compare() {
  local why line play=""
  [[ -n "$ART_DIR" ]] || return 0
  if [[ "$ART_ENGINE_USED" == 1 || "$ART_PLAY_USED" == 1 ]]; then
    why="not needed"; [[ "$ART_ENGINE_USED" != 1 ]] || why="from the artifact"
    line="not needed"; [[ "$ART_PLAY_USED" != 1 ]] || line="from the artifact"
    echo "==> build artifact: used (verified; engine ${why}, /play ${line})"
    { mkdir -p "${ORWELL_ARTIFACT_STATE_DIR:-/var/lib/orwell}" && printf '%s\n' "$ART_SHA" > "$(build_artifact_state_file)"; } 2>/dev/null || true
    rm -rf "$ART_TMP"; ART_TMP=""; ART_DIR=""
    return 0
  fi
  why="$(python3 -I -c "$_ART_PY" inputs "$ART_DIR" "$APP_DIR" 2>/dev/null)" \
    || { build_artifact_not_used "${why:-the manifest inputs cannot be checked}" 1; return 0; }
  if [[ -d "$PLAY_NEXT" ]]; then play="$PLAY_NEXT"
  elif [[ -f "${PLAY_DIR}/package.json" ]] && _same "$(play_build_fp "$PLAY_DIST")" "$(play_inputs_fp)"; then play="$PLAY_DIST"; fi
  line="$(lowprio python3 -I -c "$_ART_PY" compare "$ART_DIR" "$APP_DIR" "$play" 2>/dev/null)" || line=""
  if [[ -z "$line" ]]; then build_artifact_not_used "the comparison failed"; return 0; fi
  echo "==> build artifact: ${line}"
  { mkdir -p "${ORWELL_ARTIFACT_STATE_DIR:-/var/lib/orwell}" && printf '%s\n' "$ART_SHA" > "$(build_artifact_state_file)"; } 2>/dev/null || true
  rm -rf "$ART_TMP"; ART_TMP=""; ART_DIR=""
  return 0
}

# Put the tree back on $1: reset git, reinstall the engine + front-end dependencies a failed run could
# have damaged, and restore dist from the copy $2 (empty/absent ⇒ rebuild from source). Every step is
# `|| return 1` — callers use it inside `if`, where `set -e` is suspended.
restore_build() {
  local sha="$1" dist_src="${2:-}" rebuild=0
  git -C "$APP_DIR" reset --hard "$sha" || return 1
  release_stamp || true; release_cleanup   # the stamp must describe the commit now checked out
  if [[ "$DIST_DIRTY" -eq 1 && ! -d "$dist_src" ]]; then rebuild=1; fi
  if [[ "$rebuild" -eq 1 ]]; then
    # No copy of that build: rebuild it (needs the dev chain, then prune like the update does).
    ( cd "$APP_DIR" && npm ci --prefer-offline && npm run build ) || return 1
    stamp_dist || return 1
    ( cd "$APP_DIR" && npm prune --omit=dev ) || echo "WARN: npm prune --omit=dev failed (dev deps remain; harmless)"
  elif [[ "$ENGINE_DIRTY" -eq 1 ]]; then
    # dist is restored from its copy below, so only the RUNTIME tree is needed (what prune leaves).
    # --prefer-offline: the cache this box filled when it installed these exact pins can serve a revert
    # even if the registry is what just failed.
    ( cd "$APP_DIR" && npm ci --omit=dev --prefer-offline ) || return 1
  fi
  if [[ "$DIST_DIRTY" -eq 1 && "$rebuild" -eq 0 ]]; then
    rm -rf "${APP_DIR}/dist" || return 1
    cp -a "$dist_src" "${APP_DIR}/dist" || return 1   # keeps its stamp (if it had a trustworthy one)
  fi
  if [[ "$FE_DIRTY" -eq 1 ]]; then
    ( cd "${APP_DIR}/frontend" && install_frontend_deps ) || return 1
  fi
  return 0
}

# "Reverted" / "rollback complete" are only printed after THIS passes. It never touches the live save
# or the running services: every runtime dependency in package.json must be installed, the engine boots
# (as the current user, WITHOUT data/.env) on a free loopback port with a throwaway save dir (default
# deterministic embeddings, no model fetch) and must answer /health, and the front-end venv must import
# its web stack. It does not start the real front-end app (that would open the live app.db).
verify_runnable() {
  echo "==> verifying the restored build can start (runtime deps + throwaway engine boot + front-end import check)"
  local fe="${APP_DIR}/frontend" port tmp pid rc=1 i
  if [[ ! -f "${APP_DIR}/dist/main.js" ]]; then
    echo "  verify: ${APP_DIR}/dist/main.js is missing" >&2; return 1
  fi
  if ! ( cd "$APP_DIR" && node -e 'const fs = require("fs"); const m = Object.keys(require("./package.json").dependencies || {}).filter((p) => !fs.existsSync("node_modules/" + p + "/package.json")); if (m.length) { console.error("not installed: " + m.join(", ")); process.exit(1); }' ); then
    echo "  verify: node_modules is missing runtime dependencies" >&2; return 1
  fi
  if [[ ! -x "${fe}/.venv/bin/uvicorn" ]] || ! "${fe}/.venv/bin/python" -c 'import uvicorn, fastapi' >/dev/null 2>&1; then
    echo "  verify: the front-end virtualenv cannot import uvicorn/fastapi" >&2; return 1
  fi
  port="$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])' 2>/dev/null)" || port=""
  [[ -n "$port" ]] || { echo "  verify: could not pick a free loopback port" >&2; return 1; }
  tmp="$(mktemp -d)" || return 1
  mkdir -p "${tmp}/save"
  (
    # a stray engine must never be able to hold the update lock
    if [[ -n "${ORWELL_UPDATE_LOCK_FD:-}" ]]; then exec {ORWELL_UPDATE_LOCK_FD}>&-; fi
    cd "$APP_DIR" || exit 1
    exec env -u ORWELL_EMBEDDINGS ORWELL_ENGINE_PORT="$port" ORWELL_DATA_DIR="${tmp}/save" \
      ORWELL_ENGINE_HOST=127.0.0.1 node dist/main.js
  ) >"${tmp}/engine.log" 2>&1 &
  pid=$!
  for ((i = 0; i < 120; i++)); do
    if curl -fsS --noproxy '*' --max-time 2 "http://127.0.0.1:${port}/health" 2>/dev/null | grep -q '"ok":true'; then rc=0; break; fi
    kill -0 "$pid" 2>/dev/null || break      # it died: no point polling
    sleep 0.25
  done
  kill "$pid" 2>/dev/null || true
  for ((i = 0; i < 20; i++)); do kill -0 "$pid" 2>/dev/null || break; sleep 0.25; done
  kill -9 "$pid" 2>/dev/null || true
  wait "$pid" 2>/dev/null || true
  if [[ "$rc" -ne 0 ]]; then
    echo "  verify: the engine did not become healthy on :${port}; its output:" >&2
    tail -n 20 "${tmp}/engine.log" >&2 || true
  fi
  rm -rf "$tmp"
  return "$rc"
}

# The rollback pair — data/.update-prev (SHA) + dist.prev (that SHA's build, stamped) — is replaced ONLY
# here, once an update has fully succeeded, and the two move together. A failed attempt never reaches
# this, so the pair stays an older, mutually consistent one. Re-running at the SAME commit keeps the
# existing pair (overwriting it would make --rollback a no-op onto the version already running).
commit_rollback_pair() {
  if [[ "$(git -C "$APP_DIR" rev-parse HEAD)" == "$PREV_SHA" ]]; then
    echo "==> already on ${PREV_SHA}: keeping the existing rollback target"
    rm -rf "$STAGED_DIST"
    return 0
  fi
  mkdir -p "${APP_DIR}/data"
  # Pin the previous commit: the next --depth 1 fetch / git gc would otherwise leave it reachable only
  # through the reflog, and --rollback must not need the network just to find it.
  # The pin, .update-prev and dist.prev change as ONE unit: if any step fails, the old pin is put back so
  # the surviving (old) pair still has its commit protected from gc.
  local tmp="" old_pin   # mktemp (O_EXCL, unpredictable): data/ is writable by the unprivileged service user
  old_pin="$(git -C "$APP_DIR" rev-parse -q --verify refs/orwell/update-prev 2>/dev/null || true)"
  if ! {
    git -C "$APP_DIR" update-ref refs/orwell/update-prev "$PREV_SHA" &&
    tmp="$(mktemp "${PREV_FILE}.XXXXXX")" &&
    printf '%s' "$PREV_SHA" > "$tmp" &&
    chmod 644 "$tmp" &&
    rm -rf "$PREV_DIST" &&
    { [[ ! -d "$STAGED_DIST" ]] || mv "$STAGED_DIST" "$PREV_DIST"; } &&
    mv -f "$tmp" "$PREV_FILE"
  }; then
    [[ -n "$tmp" ]] && rm -f "$tmp"
    if [[ -n "$old_pin" ]]; then git -C "$APP_DIR" update-ref refs/orwell/update-prev "$old_pin" 2>/dev/null || true
    else git -C "$APP_DIR" update-ref -d refs/orwell/update-prev 2>/dev/null || true; fi
    echo "ERROR: could not replace the rollback pair; the previous pair (and its commit pin) is kept." >&2
    return 1
  fi
}

# A failure anywhere after the update armed itself: put the previous SHA, its dependencies and its dist
# back, verify the result starts, and ONLY THEN say "reverted". Returns 1 (restored + verified) or 3
# (the revert itself failed — said plainly, never as a success).
revert_failed_update() {
  local rc="$1"
  set +e
  # A half-finished revert is worse than a finished one: ignore Ctrl-C / stop / hangup, and a closed log
  # pipe (`orwell-update.sh | tee log` whose reader died) — SIGPIPE must not kill it between `npm ci`
  # having deleted node_modules and the restore.
  trap '' INT TERM HUP PIPE
  # …and a dead pipe also makes git/npm FAIL when they write to it, so probe stdout/stderr (a blank line
  # is harmless) and re-point a dead one at the ops log, which is also where the web run's output lands.
  local ops_log="${APP_DIR}/data/ops-update.log"
  if ! { printf '\n'; } 2>/dev/null; then { exec >>"$ops_log"; } 2>/dev/null || exec >/dev/null; fi
  if ! { printf '\n' >&2; } 2>/dev/null; then { exec 2>>"$ops_log"; } 2>/dev/null || exec 2>/dev/null; fi
  echo "ERROR: update FAILED during ${PHASE} (exit ${rc}) — restoring ${PREV_SHA}; services were NOT restarted." >&2
  # ORW-229: a /play build staged by this run never goes live (the live /play was not touched), and a build
  # interrupted mid-way leaves no temp dir behind.
  rm -rf "$PLAY_NEXT"
  if [[ -n "${PLAY_TMP:-}" ]]; then rm -rf "$PLAY_TMP"; fi
  if [[ "$ENGINE_DIRTY$FE_DIRTY$DIST_DIRTY" == "000" && "$(git -C "$APP_DIR" rev-parse HEAD)" == "$PREV_SHA" ]]; then
    # Failed before anything was touched (e.g. the fetch): there is nothing to restore, and booting a
    # second engine beside the live one could only add a false alarm.
    rm -rf "$STAGED_DIST"
    echo "==> nothing had been changed yet (${PREV_SHA} is still checked out, dependencies and build untouched); services were NOT restarted."
    RUN_REVERT="not-needed"
    ops_progress_fail "update failed during ${PHASE} — nothing had been changed (previous build untouched), services NOT restarted"
    return 1
  fi
  if restore_build "$PREV_SHA" "$STAGED_DIST" && verify_runnable; then
    rm -rf "$STAGED_DIST"
    echo "==> reverted to ${PREV_SHA}: its dependencies and build are restored and verified to start; services were NOT restarted."
    if [[ "$HOST_TOUCHED" -eq 1 ]]; then
      echo "NOTE: unit files / log policy installed from the new checkout before the failure are NOT reverted (they are idempotent; the next update re-applies them)." >&2
    fi
    RUN_REVERT="reverted"
    ops_progress_fail "update failed during ${PHASE} — reverted to ${PREV_SHA} (restored build verified to start), services NOT restarted"
    echo "Hint: retry with REF=<known-good sha|tag>, or run 'orwell-update.sh --rollback' later." >&2
    return 1
  fi
  RUN_REVERT="revert-FAILED"
  echo "ERROR: the revert FAILED — ${PREV_SHA}'s dependencies/build could NOT be restored and verified; the app may not start." >&2
  echo "       Fix the cause above, then recover with: REF=<known-good sha|tag> bash ${APP_DIR}/deploy/orwell-update.sh" >&2
  if [[ -d "$STAGED_DIST" ]]; then
    # a recovery run starts by clearing dist.staging, so keep this copy of the last-running build under its own name
    rm -rf "${STAGED_DIST}.failed"
    mv "$STAGED_DIST" "${STAGED_DIST}.failed" \
      && echo "       The build that was running when this update began is kept at ${STAGED_DIST}.failed." >&2
  fi
  ops_progress_fail "update failed during ${PHASE} AND the revert FAILED — the app may not start; recover with REF=<known-good sha|tag> orwell-update.sh (see ops-update.log)"
  return 3
}

# ORW-1475: the first real turn on the new build failed within the watch window after the switch. The rollback pair was recorded at the commit point, so the previous
# build comes back through the same hand-over in reverse: this run lets go of the update lock and becomes `--rollback` (which switches back without a watch of its own).
watch_failed_roll_back() {
  echo "==> the new build's first real turn failed within ${ORWELL_UPDATE_WATCH_SECONDS:-60}s of the switch: putting the previous build back (orwell-update.sh --rollback)"
  ! declare -F ops_progress_fail >/dev/null || ops_progress_fail "the new build's first real turn failed after the switch: rolling back to the previous build"
  [[ -z "${ORWELL_UPDATE_LOCK_FD:-}" ]] || flock -u "$ORWELL_UPDATE_LOCK_FD" 2>/dev/null || true
  export ORWELL_UPDATE_WATCH_SECONDS=0
  exec bash "${BASH_SOURCE[0]}" --rollback
}

on_update_exit() {
  local rc=$? rrc=0
  trap - EXIT
  ! declare -F update_force_flag_clear >/dev/null || update_force_flag_clear "${APP_DIR%/}/data/ops"   # ORW-485: a force request made after the wait must not outlive this run
  [[ "${__HOLD_ON:-0}" != 1 ]] || { ! declare -F update_turn_hold_end >/dev/null || update_turn_hold_end; }   # ORW-461: never leave new turns held when the update fails or is killed
  if [[ -n "${ART_TMP:-}" ]]; then rm -rf "$ART_TMP"; fi   # ORW-1700: the shadow check's download never outlives the run
  [[ "$rc" -ne 0 ]] || { ops_run_record 0; return 0; }
  if [[ "$UPDATE_ARMED" -eq 1 ]]; then
    revert_failed_update "$rc" || rrc=$?
    ops_run_record "$rrc"   # ORW-1048: written after the revert, so from/to/revert tell what really happened
    exit "$rrc"
  fi
  ops_progress_fail "${UPDATE_REFUSED:-update exited with code $rc — see ops-update.log}"
  ops_run_record "$rc"
}

# ── Rollback (B71/ops A4): return to the recorded previous SHA + ITS build, then restart. ─────
# The SHA is only paired with a dist stamped as built from that SHA (commit_rollback_pair writes both
# together); a dist.prev that does not match — or predates the stamp — is NOT trusted, the build is
# redone from source instead. Dependencies are reinstalled for that SHA (a lockfile may differ), and
# "rollback complete" is printed only after the restored build is verified to start.
if [[ "$ROLLBACK" -eq 1 ]]; then
  [[ -f "$PREV_FILE" ]] || { echo "ERROR: no previous update recorded (${PREV_FILE} missing) — nothing to roll back to." >&2; exit 1; }
  RB_SHA="$(cat "$PREV_FILE")"
  [[ "$RB_SHA" =~ ^[0-9a-fA-F]{7,64}$ ]] \
    || { echo "ERROR: ${PREV_FILE} does not hold a commit SHA — refusing to roll back." >&2; exit 1; }
  echo "==> rolling back to ${RB_SHA}"
  if ! git -C "$APP_DIR" cat-file -e "${RB_SHA}^{commit}" 2>/dev/null; then
    echo "==> ${RB_SHA} is not in the local checkout — fetching it from origin"
    git -C "$APP_DIR" fetch --depth 1 origin "$RB_SHA" \
      || { echo "ERROR: ${RB_SHA} is neither in the local checkout nor fetchable from origin — cannot roll back." >&2; exit 1; }
  fi
  RB_DIST=""
  if [[ -d "$PREV_DIST" ]]; then
    if [[ "$(cat "${PREV_DIST}/${DIST_STAMP}" 2>/dev/null || true)" == "$RB_SHA" ]]; then
      RB_DIST="$PREV_DIST"
    else
      echo "NOTE: ${PREV_DIST} is not stamped as built from ${RB_SHA} — NOT using it; rebuilding from source instead."
    fi
  fi
  # Reinstall dependencies only if that SHA's lockfiles differ from what is installed now: `npm ci`
  # deletes node_modules first, and a rollback is exactly what you run when things are already wrong
  # (possibly with the registry down). Same locks ⇒ the installed tree is already the right one.
  CUR_SHA="$(git -C "$APP_DIR" rev-parse HEAD)"
  git -C "$APP_DIR" diff --quiet "$CUR_SHA" "$RB_SHA" -- package-lock.json || ENGINE_DIRTY=1
  git -C "$APP_DIR" diff --quiet "$CUR_SHA" "$RB_SHA" -- frontend/requirements.lock.txt frontend/requirements.txt || FE_DIRTY=1
  DIST_DIRTY=1
  echo "==> restoring ${RB_SHA}: build$([[ $ENGINE_DIRTY -eq 1 ]] && echo ' + engine dependencies')$([[ $FE_DIRTY -eq 1 ]] && echo ' + front-end dependencies')"
  # ORW-229: a rollback changes what is installed, so the next update must not trust the record of the last
  # one — it reinstalls in full (and records a fresh stamp).
  rm -f "$DEPS_STAMP"
  if restore_build "$RB_SHA" "$RB_DIST" && verify_runnable; then
    play_follow_rollback || true
    # ORW-1475: a rollback is the same hand-over in reverse. A commit from before in-place updates has no slot program, so the drop-ins come out first.
    RB_SWITCHED=0
    export ORWELL_UPDATE_WATCH_SECONDS=0   # a rollback is not watched: there is nothing older to go back to
    if type orwell_inplace_reconcile >/dev/null 2>&1 && [[ "$FRONTEND_SVC" == orwell-frontend ]]; then
      orwell_inplace_reconcile "$APP_DIR" "$ENV_FILE" keep
      systemctl daemon-reload
      if [[ $RESTART_ONLY -eq 0 ]] && orwell_inplace_ready "$APP_DIR" \
         && orwell_inplace_switch "$APP_DIR" "$ENV_FILE" both "$(! declare -F update_restarted_sha_read >/dev/null || update_restarted_sha_read)"; then
        RB_SWITCHED=1
      fi
    fi
    if [[ $RB_SWITCHED -eq 0 ]]; then
      systemctl restart "$ENGINE_SVC" "$FRONTEND_SVC"
      ! declare -F orwell_inplace_verify_or_remove >/dev/null || orwell_inplace_verify_or_remove "$APP_DIR" || true
    fi
    type update_restarted_sha_write >/dev/null 2>&1 && update_restarted_sha_write "$(git -C "$APP_DIR" rev-parse HEAD)"
    echo "==> rollback complete (now on ${RB_SHA}; the restored build was verified to start)."
    exit 0
  fi
  echo "ERROR: ROLLBACK FAILED — ${RB_SHA} could not be restored and verified; the app may not start." >&2
  echo "       Services were NOT restarted. Fix the cause above and re-run --rollback, or: REF=<known-good sha|tag> bash ${APP_DIR}/deploy/orwell-update.sh" >&2
  exit 3
fi

# ── ops-progress lane: publish a live timeline for THIS update; the trap surfaces a failure ──
# (fetching → rebuilding → refreshing deps → restarting → updated). data/ops/update-status.json
# is where the web tier reads it. Any non-zero exit before the commit point below trips the EXIT trap,
# which restores the previous SHA + dependencies + dist, verifies them, and records the outcome.
export ORWELL_OPS_DIR="${APP_DIR%/}/data/ops"
ops_progress_init "update" 5
UPDATE_ARMED=0; PHASE="starting"
trap on_update_exit EXIT
trap 'exit 130' INT; trap 'exit 143' TERM; trap 'exit 129' HUP   # route signals through the EXIT trap

# ORW-398: a run that waited out a live game and woke up must not redo work another run finished. Under the lock
# (so any run that went ahead has finished), if the checkout is already at the requested ref there is nothing to
# build and nothing to restart: exit 0 before anything is touched. ORW-406: "already at the ref" also needs the
# restart marker to equal HEAD (the services run it); otherwise carry on, and the restart scope falls back to both.
if [[ "${__UD_WAITED:-0}" == 1 && $ROLLBACK -eq 0 && $SET_TOKEN -eq 0 && $NO_RESTART -eq 0 ]]; then
  if fetch_target >/dev/null 2>&1; then
    __ud_head="$(git -C "$APP_DIR" rev-parse HEAD 2>/dev/null || true)"
    __ud_tgt="$(git -C "$APP_DIR" rev-parse --verify --quiet "${TARGET}^{commit}" 2>/dev/null || true)"
    __ud_ran="$(type update_restarted_sha_read >/dev/null 2>&1 && update_restarted_sha_read || true)"
    __ud_rel="$(update_target_relation "$__ud_tgt")"
    # ORW-1473: "a later run did this update" means the deployed commit IS the requested one or CONTAINS it (a newer commit), and the services run it.
    # Any other deployed commit used to count as "not finished", and the deferred run then moved prod BACK to its own older pin (12-04: dda2215d1 over a54b4385d, a second restart 17 s later).
    case "$__ud_rel" in
      same|behind)
        if [[ -n "$__ud_head" && "$__ud_head" == "$__ud_ran" ]]; then
          if [[ "$__ud_rel" == same ]]; then
            echo "==> the code is already at the requested ref (${__ud_head:0:12}) — a deferred run has nothing to do; not restarting"
          else
            echo "==> this deferred run asked for ${__ud_tgt:0:12}; a later update already deployed ${__ud_head:0:12}, which contains it (superseded by ${__ud_head:0:12}); nothing was changed and nothing was restarted"
          fi
          [[ -z "${__UD_PROGRESS:-}" ]] || ops_progress_done "already up to date"
          exit 0
        fi
        if [[ "$__ud_rel" == behind ]]; then
          # The newer run checked its code out but the services are not on it yet: finish THAT, never go back to this run's older pin.
          echo "==> the checkout is at ${__ud_head:0:12}, newer than this run's ${__ud_tgt:0:12}; finishing the update on ${__ud_head:0:12} (never moving back)"
          REF="$__ud_head"
        fi ;;
    esac
  fi
fi

# ORW-1459: the CI gate runs BEFORE anything is touched. If the newest green commit is the one already running (and the services run it), there is
# nothing to deploy and nothing to restart (a restart would cut a live game): exit 0. A refusal is recorded plainly in the status file.
if [[ $ROLLBACK -eq 0 && $SET_TOKEN -eq 0 && -z "${REF:-}" && $SKIP_CI_GATE -eq 0 ]]; then
  PHASE="checking the CI state of ${BRANCH}"
  ci_gate_pick || exit 1
  if [[ "$CI_GATE_PICKED" == "$(git -C "$APP_DIR" rev-parse HEAD 2>/dev/null)" ]] \
     && { ! type update_restarted_sha_read >/dev/null 2>&1 || [[ "$CI_GATE_PICKED" == "$(update_restarted_sha_read)" ]]; }; then
    echo "==> already on the newest green commit (${CI_GATE_PICKED:0:12}); nothing to deploy, not restarting"
    [[ -z "${__UD_PROGRESS:-}" ]] || ops_progress_done "already on the newest green commit"
    exit 0
  fi
fi

echo "==> updating orwell in ${APP_DIR} (save in ${APP_DIR}/data is preserved)"
PREV_SHA="$(git -C "$APP_DIR" rev-parse HEAD)"
# ORW-229: take the record of the last successful update, then delete it BEFORE anything changes (and before
# the snapshot below, so no copy of dist/ carries it): if this run does not reach its commit point, the next
# one finds no stamp and reinstalls in full.
DEPS_STAMP_TEXT="$(read_deps_stamp)"
rm -f "$DEPS_STAMP"
# Hold the running build aside so a failed update can restore it untouched. dist.prev + data/.update-prev
# (the --rollback pair) are NOT touched until the update fully succeeds — see commit_rollback_pair.
snapshot_running_dist
UPDATE_ARMED=1

# Fetch + check out the TARGET (a pinned REF wins over the branch tip).
PHASE="fetching the target"
ops_progress_step 1 "fetching latest code"
fetch_target
# ORW-1473: an update never moves prod to an ANCESTOR of what is deployed on its own: going back is --rollback. Two kinds of run may still do it, because a person asked for exactly that
# commit just now: a pin (REF=<sha>) run at once, and ORWELL_UPDATE_ALLOW_OLDER=1. A run that is not such a request is refused: the follow-main run (it picks the newest GREEN commit, which can be an
# ancestor), and a pinned run that DEFERRED and woke later (the 12-04 incident; the under-lock check above normally exits it first).
if [[ $ROLLBACK -eq 0 ]]; then
  __rel_tgt="$(git -C "$APP_DIR" rev-parse --verify --quiet "${TARGET}^{commit}" 2>/dev/null || true)"
  if [[ "$(update_target_relation "$__rel_tgt")" == behind ]]; then
    if [[ "${ORWELL_UPDATE_ALLOW_OLDER:-0}" == 1 || ( -n "$REF" && "${__UD_WAITED:-0}" != 1 ) ]]; then
      echo "WARNING: moving this install BACK: ${__rel_tgt:0:12} is an ancestor of the deployed $(git -C "$APP_DIR" rev-parse --short=12 HEAD) (an explicit pin or ORWELL_UPDATE_ALLOW_OLDER=1). --rollback is the usual way back." >&2
    else
      echo "ERROR: refusing to move this install back: ${__rel_tgt:0:12} is an ancestor of the deployed $(git -C "$APP_DIR" rev-parse --short=12 HEAD). Nothing was changed. To return to the previous build use: orwell-update.sh --rollback; to deploy an older commit on purpose pin it (REF=<sha>) at a terminal, or set ORWELL_UPDATE_ALLOW_OLDER=1." >&2
      UPDATE_ARMED=0; exit 1   # only the fetch has run
    fi
  fi
fi
# ORW-1700: fetch and verify the CI build artifact of the target (shadow mode: never fails the update, changes nothing it builds).
if [[ $ROLLBACK -eq 0 ]]; then
  build_artifact_fetch "$(git -C "$APP_DIR" rev-parse --verify --quiet "${TARGET}^{commit}" 2>/dev/null || true)" || true
fi
PHASE="planning the release version"
release_plan "$TARGET" || { UPDATE_ARMED=0; release_cleanup; exit 1; }   # nothing but the fetch has changed yet
git -C "$APP_DIR" reset --hard "$TARGET"
# ORW-1475: take the target's own in-place helpers (a target without them keeps the functions loaded above, which then take the drop-ins out).
[[ ! -r "${APP_DIR}/deploy/orwell-inplace.sh" ]] || . "${APP_DIR}/deploy/orwell-inplace.sh"
ENGINE_INPUTS_FP="$(engine_inputs_fp)"; ENGINE_DEPS_FP="$(engine_deps_fp)"; FRONTEND_DEPS_FP="$(frontend_deps_fp)"

# Build BEFORE committing to the swap (B71/ops A4): a failed build must leave the services on the
# PREVIOUS checkout + build — never a new tree with a stale dist, never a restart into a broken build.
# `npm ci` deletes node_modules first, so a failure here (or later) restores the previous dependencies
# too — see revert_failed_update.
echo "==> rebuild engine (the update commits only if everything below succeeds)"
PHASE="the engine build"
ops_progress_step 2 "rebuilding engine"
cd "$APP_DIR"
ENGINE_PLAN="$(engine_plan)"
build_artifact_check || true   # ORW-1700: may the verified CI artifact stand in for the build below?
if [[ "${ENGINE_PLAN%%:*}" != reuse ]] && build_artifact_install_engine "${ENGINE_PLAN%%:*}"; then
  echo "==> engine: installed from the verified CI build artifact (runtime dependencies only; no esbuild, no dev chain on this box)"
else
# >>> install-recipe (ORW-1597: part of the install record — see install_recipe_fp)
case "${ENGINE_PLAN%%:*}" in
  reuse)
    # ORW-229: dist/ and node_modules are exactly what this commit would build, so neither is touched; dist/ is
    # only re-stamped as this commit's build (DIST_DIRTY: a later failure puts the old stamp back).
    echo "==> engine unchanged since the last successful update — keeping its node_modules and build (no npm ci, no rebuild)"
    DIST_DIRTY=1
    stamp_dist
    ;;
  chain)
    # ORW-229: node_modules is the pruned runtime tree of this exact lockfile; `npm install` only adds back
    # the build tools (esbuild, …) from the local cache. --no-save: it never rewrites package*.json.
    echo "==> engine dependencies unchanged — restoring only the build tools the last update pruned (npm install from the local cache), not a full npm ci"
    ENGINE_DIRTY=1
    if ! lowprio npm install --include=dev --no-save --prefer-offline --no-audit --no-fund; then
      echo "WARN: restoring the build tools failed — falling back to a clean npm ci"
      lowprio npm ci
    fi
    ;;
  *)
    echo "==> full engine install (npm ci): ${ENGINE_PLAN#*:}"
    ENGINE_DIRTY=1
    lowprio npm ci
    ;;
esac
if [[ "${ENGINE_PLAN%%:*}" != reuse ]]; then
  DIST_DIRTY=1
  rm -f "${APP_DIR}/dist/${DIST_STAMP}"   # a partial dist must never carry a stamp
  lowprio npm run build
  stamp_dist

  # Production hardening: the host runs the BUNDLED engine (dist/main.js + the 3 pinned native deps),
  # so once the build above is done it needs only the RUNTIME tree. Drop the dev/build chain
  # (esbuild, vitest, cucumber, …) so the deployed box doesn't carry its advisories (npm audit: all
  # dev-chain — see README "Dependency advisories"). Non-fatal; the next update re-installs it to build.
  lowprio npm prune --omit=dev || echo "WARN: npm prune --omit=dev failed (dev deps remain; harmless)"
fi
# <<< install-recipe
fi

# ORW-229: the React /play app — non-fatal by construction (see build_play_app); goes live after the commit point.
PHASE="the /play build (non-fatal)"
build_play_app || true
# ORW-1700: compare the box's build with the verified artifact (one log line; never fails the update).
build_artifact_compare || true
PHASE="the engine build"

# ── FINDING #3 — resolve the service USER/GROUP (mirrors orwell-oobe-reset.sh's resolution, ~L368):
# needed both to drop privileges for the sqlite cruft-cleanup below AND to restore ownership after the
# root-run build/dep/prefetch/cleanup steps. Prefer an explicit override, then the unit's own User=,
# then the conventional `orwell`. Layout-agnostic on purpose — a legacy bbai box's files must also be
# left readable by its unprivileged service.
SVC_USER="${ORWELL_SERVICE_USER:-}"
[[ -n "$SVC_USER" ]] || SVC_USER="$(systemctl show -p User --value "$FRONTEND_SVC" 2>/dev/null || true)"
[[ -n "$SVC_USER" ]] || SVC_USER="$(systemctl show -p User --value "$ENGINE_SVC" 2>/dev/null || true)"
[[ -n "$SVC_USER" ]] || SVC_USER="orwell"
SVC_GROUP="$SVC_USER"
if id "$SVC_USER" >/dev/null 2>&1; then
  SVC_GROUP="$(id -gn "$SVC_USER" 2>/dev/null || printf '%s' "$SVC_USER")"
fi

# Run sqlite3 as the service USER, never as root: a root-run write against data/app.db while the FE is
# up leaves root-owned app.db-wal/-shm sidecars that make the unprivileged FE hit "readonly database" /
# "database is locked". Drop privileges with runuser when we are root and the user resolves; otherwise
# (already unprivileged, or no runuser) run in-process. The service user owns the DB in normal
# operation, and the chown below re-affirms it.
_svc_sqlite3_can_drop() {
  [[ "$(id -u)" -ne 0 ]] && return 0
  command -v runuser >/dev/null 2>&1 && id "${SVC_USER:-orwell}" >/dev/null 2>&1 && [[ "${SVC_USER:-orwell}" != root ]]
}
# ORW-495: as root with no way to drop privileges this REFUSES (returns 4) instead of running sqlite3 as root.
_svc_sqlite3() {
  _svc_sqlite3_can_drop || return 4
  if [[ "$(id -u)" -eq 0 ]]; then
    runuser -u "${SVC_USER:-orwell}" -- sqlite3 "$@"
  else
    sqlite3 "$@"
  fi
}

# The inherited MCP-server rows the game build drops (issue #636): a browser / playwright server, or the RAG /
# Memory / Email built-ins. A fixed clause of this script (never data), shared by both cleanup paths below.
_CRUFT_MCP_WHERE="lower(name) LIKE '%browser%' OR lower(name) LIKE '%playwright%' OR lower(command) LIKE '%playwright%' OR lower(args) LIKE '%@playwright/mcp%' OR lower(name) IN ('memory','rag','email') OR lower(id) IN ('memory','rag','email','builtin_browser')"
# The production box has python3 but NO sqlite3 command-line tool, so a CLI-only cleanup never ran there (the
# ORW-233 gap). This uses python3's built-in sqlite3 module instead: the existing DB only (mode=rw never creates
# one), a 2 s busy timeout, one transaction, an isolated interpreter (-I). Exit codes: 0 = printed the number of
# rows removed (nothing printed: no mcp_servers table) · 5 = no sqlite3 module · anything else = not written.
_CRUFT_MCP_PY='
import sys
try:
    import sqlite3
    from urllib.parse import quote
except ImportError:
    sys.exit(5)
try:
    con = sqlite3.connect("file:" + quote(sys.argv[1]) + "?mode=rw", uri=True, timeout=2)
    try:
        if con.execute("SELECT 1 FROM sqlite_master WHERE type=? AND name=?", ("table", "mcp_servers")).fetchone() is None:
            sys.exit(0)
        with con:
            removed = con.execute("DELETE FROM mcp_servers WHERE " + sys.argv[2]).rowcount
    finally:
        con.close()
except sqlite3.Error as e:
    sys.stderr.write("%s\n" % e)
    sys.exit(3)
print(removed)
'
# Run it as the service user, NEVER as root (root-owned -journal/-wal sidecars break the FE). As root with no
# way to drop privileges it does not write at all (4). 5 = python3 or its sqlite3 module is missing.
_svc_cleanup_mcp_rows_py() {
  local db="$1" u="${SVC_USER:-orwell}"
  command -v python3 >/dev/null 2>&1 || return 5
  local -a runner=()
  if [[ "$(id -u)" -eq 0 ]]; then
    if command -v runuser >/dev/null 2>&1 && id "$u" >/dev/null 2>&1 && [[ "$u" != root ]]; then
      runner=(runuser -u "$u" --)
    else
      return 4
    fi
  fi
  # `cd /`: the service user may not be able to enter the directory the updater was started in. ORW-496: so the path is made absolute first.
  ! declare -F _update_abs_path >/dev/null || db="$(_update_abs_path "$db")"
  ( cd / && timeout 20 "${runner[@]}" python3 -I -c "$_CRUFT_MCP_PY" "$db" "$_CRUFT_MCP_WHERE" )
}

# ── data/.env reconcile: opt-in feature flags + the two security keys install.sh writes that the
#    updater used to miss (ROOT CAUSE of "a built feature / admin is silently OFF on an old box") ───────
# orwell-install.sh writes a set of deploy defaults into data/.env, but the updater reconciled NONE of
# them — a box provisioned before any given key was added never got it. Backfill them idempotently,
# add-if-absent + never-clobber, in ONE atomic rewrite (same mktemp idiom as --set-token; existing
# content + ordering preserved, new keys append at the end). Three categories:
#   1. the opt-in FEATURE flags — from the SAME shared source install writes from
#      (deploy/orwell-env-defaults.sh) so install + update cannot drift. Missing ORWELL_EMBEDDINGS is the
#      one that got noticed (⇒ DEGRADED deterministic semantic recall — ROOT CAUSE A).
#   2. ORWELL_ENGINE_MULTIUSER=1 — unset ⇒ the engine routes a missing x-orwell-user header to a shared
#      "default" sandbox (weakened cross-user isolation, feature 0021). Default 1, matching install.
#   3. ORWELL_ENGINE_ADMIN_TOKEN — MINTED fresh when absent (never copied from ORWELL_ENGINE_TOKEN: one
#      bearer must not grant both any-user impersonation AND God Mode — audit E27). A box missing it has
#      admin/God-Mode fail-closed-disabled; minting restores it, using install.sh's exact openssl idiom.
# Runs BEFORE the model prefetch below so ORWELL_EMBED_CACHE is settled and the prefetch warms the EXACT
# dir the engine reads. A box with no data/.env is skipped (the systemd EnvironmentFile is optional `-`).
# Prefer the freshly-pulled lib in the checkout; fall back to this script's own dir (the pushed /tmp copy
# carries only the updater, so the checkout copy is the real one).
PHASE="the data/.env reconcile"
ENV_DEFAULTS_LIB="${APP_DIR}/deploy/orwell-env-defaults.sh"
[[ -r "$ENV_DEFAULTS_LIB" ]] || ENV_DEFAULTS_LIB="${__here}/orwell-env-defaults.sh"
if [[ -f "$ENV_FILE" && -r "$ENV_DEFAULTS_LIB" ]]; then
  . "$ENV_DEFAULTS_LIB"
  RECON_TMP="$(mktemp "${APP_DIR}/data/.env.optin.XXXXXX")"
  cat "$ENV_FILE" > "$RECON_TMP"                 # preserve all existing content + ordering
  recon_added=""
  # Append KEY=VALUE only when KEY is genuinely ABSENT — idempotent (a re-run is a no-op) and it never
  # clobbers an operator's own value (or an intentional `KEY=0` opt-out). The `if grep` keeps grep's
  # no-match exit off `set -e`.
  _env_add_if_absent() {   # $1=key  $2=value
    if grep -qs "^${1}=" "$ENV_FILE"; then return 0; fi
    printf '%s=%s\n' "$1" "$2" >> "$RECON_TMP"
    recon_added="${recon_added} ${1}"
  }
  # 1. opt-in feature flags (shared single source) — pass the box's data dir so ORWELL_EMBED_CACHE
  #    resolves to <data>/models (== the prefetch --cache-dir resolved below).
  while IFS='=' read -r _key _val; do
    [[ -n "$_key" ]] || continue
    _env_add_if_absent "$_key" "$_val"
  done < <(orwell_optin_env_defaults "${APP_DIR}/data")
  # 2. multi-user identity (cross-user isolation)
  _env_add_if_absent "ORWELL_ENGINE_MULTIUSER" "1"
  # 3a. ORW-241: the engine's player-route secret — MINTED when neither it nor its legacy name is set (an engine with no token is
  #     open on loopback). Never copied from the admin token: each secret is drawn fresh, install.sh's exact idiom. Both services
  #     read data/.env and restart together below, so the front end sends the same token the engine starts requiring.
  if ! grep -qs '^ORWELL_ENGINE_TOKEN=' "$ENV_FILE" && ! grep -qs '^BBAI_ENGINE_TOKEN=' "$ENV_FILE"; then
    _engine_secret="$(openssl rand -hex 32 2>/dev/null || head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')"
    printf 'ORWELL_ENGINE_TOKEN=%s\n' "$_engine_secret" >> "$RECON_TMP"
    recon_added="${recon_added} ORWELL_ENGINE_TOKEN(minted)"
    ENGINE_TOKEN_MINTED=1    # ORW-241: the restart below then covers both services, so the engine requires it this update
  fi
  # 3. admin/God-Mode secret — MINTED (not defaulted/copied) only when absent, install.sh's exact idiom.
  if ! grep -qs '^ORWELL_ENGINE_ADMIN_TOKEN=' "$ENV_FILE"; then
    _admin_secret="$(openssl rand -hex 32 2>/dev/null || head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')"
    printf 'ORWELL_ENGINE_ADMIN_TOKEN=%s\n' "$_admin_secret" >> "$RECON_TMP"
    recon_added="${recon_added} ORWELL_ENGINE_ADMIN_TOKEN(minted)"
  fi
  if [[ -n "$recon_added" ]]; then
    chmod --reference="$ENV_FILE" "$RECON_TMP" 2>/dev/null || chmod 600 "$RECON_TMP"
    mv "$RECON_TMP" "$ENV_FILE"
    echo "==> reconciled data/.env — added keys the install predated:${recon_added}"
    case " $recon_added " in
      *" ORWELL_EMBEDDINGS "*) echo "    (incl. ORWELL_EMBEDDINGS=fastembed — real semantic recall re-armed; prefetched below into the engine's cache dir, so the next boot is offline + non-degraded)" ;;
    esac
  else
    rm -f "$RECON_TMP"      # every key already present ⇒ a true no-op (idempotent re-run)
  fi
fi

# ORW-179: no front-end internal token is minted any more (the ops scripts log in as an admin); a box's old ORWELL_INTERNAL_TOKEN line is inert.

# Resolve the embedding-model cache dir the ENGINE will actually read, so the prefetch below warms the
# SAME dir. A box installed with a custom DATA_DIR pins ORWELL_EMBED_CACHE off it — hardcoding
# ${APP_DIR}/data/models would prefetch to the wrong dir and the engine would still see an empty cache
# and re-download / degrade. Priority: the (now-reconciled) ORWELL_EMBED_CACHE in data/.env → the box's
# data dir (ORWELL_DATA_DIR minus its /saves leaf) + /models → ${APP_DIR}/data/models.
EMBED_CACHE_DIR=""
if [[ -f "$ENV_FILE" ]]; then
  EMBED_CACHE_DIR="$(sed -n 's/^ORWELL_EMBED_CACHE=//p' "$ENV_FILE" | tail -n1)"
  if [[ -z "$EMBED_CACHE_DIR" ]]; then
    _box_saves="$(sed -n 's/^ORWELL_DATA_DIR=//p' "$ENV_FILE" | tail -n1)"
    [[ -n "$_box_saves" ]] && EMBED_CACHE_DIR="${_box_saves%/saves}/models"
  fi
fi
EMBED_CACHE_DIR="${EMBED_CACHE_DIR:-${APP_DIR}/data/models}"

# Prefetch the pinned embedding model cache (ADR 0004 / E86a) — FIRST-CLASS on every update, not just
# fresh installs (ROOT CAUSE B of "semantic recall silently degraded on an old box"): a box provisioned
# before the fastembed default has its model cache EMPTY, so even once ORWELL_EMBEDDINGS is backfilled
# above the engine's boot warm-up would need the network and quietly fall back. Prefetching here (into
# the resolved $EMBED_CACHE_DIR, identical to orwell-install.sh's prefetch_model) makes that cache
# offline-capable, so the next boot uses real embeddings. A no-op when already cached; non-fatal on
# failure (the engine still boots + retries at boot).
echo "==> embedding model prefetch into ${EMBED_CACHE_DIR} (no-op when cached)"
# A11: onnxruntime logs a harmless `pthread_setaffinity_np … error code: 22` (twice) inside an LXC
# restricted cpuset — the thread pool just runs unpinned (inference unaffected; fastembed-js doesn't
# expose ORT's intraOpNumThreads to silence it at the source). Filter that one benign stderr line so
# the update output doesn't look alarming; every other message still surfaces. The trailing `|| true`
# is load-bearing: `grep -v` exits 1 when it filters out ALL input (the affinity warning is often the
# only stderr a successful prefetch emits), so its no-match status must never read as a failure.
#
# We CAPTURE the combined output and CLASSIFY the failure class per the owner no-silent-failure ruling
# (2026-07-14): a genuine warm-up CRASH (the #1590 tar-import class) is a REAL defect that degrades
# EVERY boot and must be shown RED; a plain model-download failure stays a benign WARN (the engine
# retries at boot). Non-fatal either way — an update must not brick the box on embeddings.
# shellcheck source=deploy/smoke_embeddings.sh
. "${APP_DIR}/deploy/smoke_embeddings.sh"
_pf_log="$(mktemp)"; _pf_rc=0
if lowprio node "${APP_DIR}/dist/embedWorker.js" --prefetch --cache-dir "$EMBED_CACHE_DIR" >"$_pf_log" 2>&1; then :; else _pf_rc=$?; fi
grep -vE 'pthread_setaffinity_np.*error code: 22' "$_pf_log" >&2 || true
if [[ "$_pf_rc" -ne 0 ]]; then
  if [[ "$(classify_prefetch_outcome "$_pf_rc" "$(cat "$_pf_log")")" == "import-fail" ]]; then
    echo "!! REAL FAILURE (embeddings): fastembed CRASHED on import/warm-up — NOT a download problem." >&2
    echo "   Semantic recall will run DEGRADED (deterministic) on EVERY boot until this is fixed. This is a" >&2
    echo "   build/dependency defect (e.g. the tar@7 ESM regression, #1590), not a transient. Reproduce with:" >&2
    echo "     node ${APP_DIR}/dist/embedWorker.js --prefetch --cache-dir ${EMBED_CACHE_DIR}" >&2
  else
    echo "WARN: embedding model prefetch FAILED — semantic recall will run DEGRADED (deterministic"
    echo "      fallback) until the model is cached. The engine retries the prefetch at boot; if it keeps"
    echo "      failing, check the engine boot log (journalctl -u ${ENGINE_SVC}) for the real ONNX/RAM/download error."
  fi
fi
rm -f "$_pf_log"

echo "==> refresh front-end deps"
PHASE="the front-end dependency install"
ops_progress_step 3 "refreshing front-end deps"
cd "${APP_DIR}/frontend"
if frontend_deps_unchanged; then
  # ORW-229: same lockfile + interpreter as the last successful update, and the venv still holds exactly
  # what it installed — `pip install` would be a slow no-op.
  echo "==> front-end dependencies unchanged since the last successful update — skipping pip install"
else
  FE_DIRTY=1
  install_frontend_deps
fi

# ── Issue #636 — converge an existing box to the lean game build ───────────────────────────────
# The FE is vendored from a larger workspace whose browser (Playwright NPX), ChromaDB RAG
# ToolIndex, and RAG/Memory/Email built-in MCP servers have NO role in the Big Brother game.
# The new code stops STARTING them in the game build, but a box updated from an older build may
# still carry their leftovers (a warmed npx cache, an admin-added MCP-server DB row, a stale
# CHROMADB_HOST). Clean those up so the updated box converges to the lean game build.
#
# Conservative + fail-soft by construction: every step only touches what genuinely exists, only
# under the game build, and NEVER fails the update (each guarded; the function always returns 0).
# Runs in-container after the deps refresh, before the restart, so the restart boots clean.
game_build_on() {
  # Mirror src.settings.game_build_enabled(): default ON; OFF only on an explicit falsey value.
  local raw
  raw="$(sed -n 's/^ORWELL_GAME_BUILD=//p' "$ENV_FILE" 2>/dev/null | tail -n1)"
  [[ -n "$raw" ]] || raw="$(sed -n 's/^BBAI_GAME_BUILD=//p' "$ENV_FILE" 2>/dev/null | tail -n1)"
  case "$(printf '%s' "$raw" | tr '[:upper:]' '[:lower:]' | tr -d '[:space:]')" in
    0|false|no|off|n) return 1 ;;   # full workspace — leave everything in place
    *)                return 0 ;;   # unset/anything else ⇒ game build (the product default)
  esac
}

cleanup_inherited_cruft() {
  # Full workspace keeps everything inherited — nothing to clean.
  game_build_on || { echo "==> full-workspace build: leaving inherited subsystems in place"; return 0; }

  echo "==> game build: cleaning inherited-workspace cruft (browser MCP / ChromaDB / RAG-Memory-Email)"

  # 1) Drop the @playwright/mcp npx cache entry if it was ever warmed. `npm cache npx ls/rm` is the
  #    documented way; older npm lacks the `npx` subcommand, so fall back to pruning the on-disk
  #    _npx cache dir. Both are best-effort and a miss is a no-op.
  if command -v npm >/dev/null 2>&1; then
    if npm cache npx ls >/dev/null 2>&1; then
      npm cache npx rm "$(npm cache npx ls 2>/dev/null | awk '/@playwright\/mcp/{print $1}')" >/dev/null 2>&1 \
        || npm cache npx rm '@playwright/mcp' >/dev/null 2>&1 || true
    fi
  fi
  local npx_cache="${HOME:-/root}/.npm/_npx"
  if [[ -d "$npx_cache" ]]; then
    # Each entry is a hashed dir; only remove ones that actually pulled @playwright/mcp.
    while IFS= read -r d; do
      [[ -n "$d" ]] && rm -rf "$d" && echo "    removed npx cache entry: $d"
    done < <(grep -rls '@playwright/mcp' "$npx_cache" 2>/dev/null \
               | sed 's#/[^/]*$##' | sort -u || true)
  fi

  # 2) Drop any admin-added MCP-server DB rows referencing browser/playwright/memory/rag/email.
  #    Built-in servers are NOT persisted (registered at boot), so this only ever touches a row an
  #    operator added by hand. Guarded: skip if there's no db or no table; never fails the update.
  # FINDING #3 — every write here runs as the service user, never as root: as ROOT while the FE is up,
  # even a SELECT can create/checkpoint root-owned app.db-wal/-shm sidecars that then make the
  # unprivileged FE hit "readonly database" / "database is locked"; the DELETE is the same hazard.
  # Running as the DB's owner keeps every sidecar owned by that user. python3's sqlite3 module first
  # (the production box has no sqlite3 CLI); the CLI path only on a box without python3.
  local db="${ORWELL_FE_DATA_DIR:-${APP_DIR}/frontend/data}/app.db"; ! declare -F update_fe_db_path >/dev/null || db="$(update_fe_db_path "$APP_DIR" "${APP_DIR}/data/.env" "$db")"   # the FE store (frontend/data, or its DATABASE_URL), not engine data/
  local removed="" rc=0 errf="" why=""
  if [[ -f "$db" ]]; then
    # Keep the writer's stderr so a failure note can say WHY (locked, corrupt, permission): its first line,
    # printable characters only, capped.
    errf="$(mktemp 2>/dev/null)" || errf=""
    removed="$(_svc_cleanup_mcp_rows_py "$db" 2>"${errf:-/dev/null}")" || rc=$?
    if [[ -n "$errf" ]]; then
      IFS= read -r why < "$errf" 2>/dev/null || true
      why="${why//[^[:print:]]/}"; why="${why:0:160}"
      rm -f "$errf"
    fi
    if (( rc == 5 )); then
      # ORW-495: the CLI fallback (a box without python3). Never as root; rc stays nonzero unless it confirmed it ran.
      if ! command -v sqlite3 >/dev/null 2>&1; then
        why="no python3 sqlite3 module and no sqlite3 CLI"
      elif ! _svc_sqlite3_can_drop; then
        rc=4
      else
        local before after has
        if has="$(_svc_sqlite3 "$db" "SELECT 1 FROM sqlite_master WHERE type='table' AND name='mcp_servers' LIMIT 1;" 2>/dev/null)"; then
          if [[ "$has" != *1* ]]; then
            rc=0   # no mcp_servers table: nothing to clean (confirmed)
          else
            before="$(_svc_sqlite3 "$db" "SELECT count(*) FROM mcp_servers;" 2>/dev/null)" || before=""
            if _svc_sqlite3 "$db" "DELETE FROM mcp_servers WHERE ${_CRUFT_MCP_WHERE};" 2>/dev/null; then
              after="$(_svc_sqlite3 "$db" "SELECT count(*) FROM mcp_servers;" 2>/dev/null)" || after=""
              if [[ "$before" =~ ^[0-9]+$ && "$after" =~ ^[0-9]+$ ]]; then
                rc=0
                (( before > after )) && removed=$(( before - after ))
              else
                why="sqlite3 CLI could not confirm the row count"
              fi
            else
              why="sqlite3 CLI DELETE failed"
            fi
          fi
        else
          why="sqlite3 CLI could not read app.db"
        fi
      fi
    fi
    if (( rc == 0 )) && [[ "$removed" =~ ^[0-9]+$ ]] && (( removed > 0 )); then
      echo "    removed ${removed} inherited MCP-server config row(s) from app.db"
    elif (( rc == 4 )); then
      # Never silent: the cleanup did not run because the front end's DB is never written as root.
      echo "    note: cruft cleanup skipped: cannot drop to a non-root service user (check ORWELL_SERVICE_USER and runuser); the DB is never written as root"
    elif (( rc != 0 )); then
      echo "    note: could not clean inherited MCP-server rows from app.db this time (${why:-busy or unreadable}); the next update retries"
    fi
  fi

  # 3) Neutralize a stale CHROMADB_HOST/CHROMADB_PORT in data/.env: under the game build the RAG
  #    ToolIndex is no longer wired, and a leftover CHROMADB_HOST would re-arm it. Comment the
  #    line(s) out rather than delete, so flipping back to the full workspace is a one-line edit.
  if [[ -f "$ENV_FILE" ]] && grep -qE '^[[:space:]]*CHROMADB_(HOST|PORT)=' "$ENV_FILE" 2>/dev/null; then
    local tmp_env
    tmp_env="$(mktemp "${APP_DIR}/data/.env.cruft.XXXXXX")"
    sed -E 's/^([[:space:]]*CHROMADB_(HOST|PORT)=)/# disabled by orwell-update (game build, issue #636): \1/' \
      "$ENV_FILE" > "$tmp_env" 2>/dev/null && {
        chmod --reference="$ENV_FILE" "$tmp_env" 2>/dev/null || chmod 600 "$tmp_env"
        mv "$tmp_env" "$ENV_FILE"
        echo "    neutralized stale CHROMADB_HOST/PORT in data/.env (game build does not use RAG)"
      } || rm -f "$tmp_env"
  fi

  return 0
}
cleanup_inherited_cruft || true

PHASE="the host reconcile (ownership, login panel, systemd units)"
HOST_TOUCHED=1
# ── FINDING #3 — settle OWNERSHIP after the root-run build (git reset, npm ci/build/prune, pip, the
# embedding prefetch and the app.db cruft-cleanup above all ran as root). Same model as
# orwell-install.sh's ownership(); on a box installed before it, this run also MIGRATES the old
# orwell-owned code tree back to root. Runs BEFORE the restart so the services boot able to write.
# Layout-agnostic + best-effort (a missing service user just skips it, with a warning); idempotent.
# ── Ownership model (least privilege) ──────────────────────────────────────────────────────────
# The CODE tree (the checkout, deploy/, dist/, node_modules, frontend/.venv, …) stays ROOT-owned and
# is never group/world-writable: the root-run ops units (orwell-ops-*.service) execute scripts out
# of deploy/, and the app units are sandboxed read-only outside their ReadWritePaths, so the service
# user has no need to write code — and must not be able to, or a compromised service could edit
# what root runs next. Only the dirs the services legitimately write are handed to it: data/ (or a
# custom DATA_DIR), frontend/data, backups/ (orwell-backup.service runs as the service user) and
# .orwell-data (the engine's default save dir when ORWELL_DATA_DIR is unset — legacy/dev layouts).
# KEEP THIS FUNCTION BYTE-IDENTICAL in orwell-install.sh and orwell-update.sh (a test pins it).
orwell_apply_ownership() {   # $1 app dir · $2 service user · $3 service group · $4… extra writable dirs
  local app="${1%/}" user="$2" group="$3" d ruid rgid uid gid; shift 3
  local -a rw=("${app}/data" "${app}/frontend/data" "${app}/backups" "${app}/.orwell-data")
  for d in "$@"; do rw+=("${d%/}"); done
  local -a prune=()
  for d in "${rw[@]}"; do prune+=(-path "$d" -o); done
  # ORW-1700: act only on what is wrong. chown and chmod write every inode they touch (ctime), even when
  # nothing changes, so a pass over an already-settled tree must not call them at all. The ids are
  # resolved by name, as chown resolves them; one that does not resolve fails the pass.
  ruid="$(id -u root)" || return 1
  rgid="$(getent group root | cut -d: -f3)" || return 1
  uid="$(id -u "$user")" || return 1
  gid="$(getent group "$group" | cut -d: -f3)" || return 1
  [[ "$ruid$rgid$uid$gid" =~ ^[0-9]+$ && -n "$rgid" && -n "$gid" ]] || return 1
  # 1. A chown also clears a file capability (the security.capability xattr), and the old pass chowned the
  #    whole code tree, so no capability there survived an update. Keep that without the chown: a read-only
  #    scan finds the files that carry one (getcap -r, else python3's listxattr, else getfattr) and only those
  #    lose it (setcap -r; a chown where setcap is missing). A file on another filesystem or in a writable dir
  #    is left alone, as the old find (-xdev, pruned) left it. No scanner, or a report that does not read as
  #    plain paths of this tree: the code tree is chowned whole, as the old pass did.
  local caps p dev ok=1; local -a strip=()
  dev="$(stat -c %d "$app")" || return 1
  if command -v getcap >/dev/null 2>&1; then
    # "<path> cap_x=ep" (or the older "<path> = cap_x+ep"); unreadable entries go to stderr
    caps="$(getcap -r "$app" 2>/dev/null | sed -E 's/ (= )?[^ ]*$//')" || ok=0
  elif command -v python3 >/dev/null 2>&1; then
    caps="$( (set -o pipefail; find "$app" -xdev \( "${prune[@]}" -false \) -prune -o -type f -print0 | python3 -c '
import errno, os, sys
for p in sys.stdin.buffer.read().split(b"\0"):
    try:
        if p and "security.capability" in os.listxattr(p, follow_symlinks=False):
            if b"\n" in p:
                sys.exit(3)
            sys.stdout.buffer.write(p + b"\n")
    except OSError as e:
        if e.errno not in (errno.ENOTSUP, errno.ENOENT):
            raise
') )" || ok=0
  elif command -v getfattr >/dev/null 2>&1; then
    caps="$(getfattr -R -P --absolute-names -m '^security\.capability$' "$app" 2>/dev/null | sed -n 's/^# file: //p')" || ok=0
  else
    ok=0
  fi
  if [[ $ok -eq 1 ]]; then
    while IFS= read -r p; do
      [[ -n "$p" ]] || continue
      if [[ "$p" != "$app"/* || ! -f "$p" || -L "$p" ]]; then ok=0; break; fi
      for d in "${rw[@]}"; do [[ "$p" != "$d" && "$p" != "$d"/* ]] || continue 2; done
      [[ "$(stat -c %d "$p")" == "$dev" ]] || continue
      strip+=("$p")
    done <<<"$caps"
  fi
  if [[ $ok -eq 0 ]]; then
    echo "WARN: no usable file-capability scan (getcap / python3 / getfattr) — chowning the code tree whole, as before" >&2
    find "$app" -xdev \( "${prune[@]}" -false \) -prune -o -exec chown -h root:root {} + || return 1
  elif [[ ${#strip[@]} -gt 0 ]]; then
    if command -v setcap >/dev/null 2>&1; then
      for p in "${strip[@]}"; do setcap -r "$p" || return 1; done
    else
      chown -h root:root "${strip[@]}" || return 1
    fi
  fi
  # 2. Everything outside the writable dirs: root:root, and no group/other write bit left behind by
  #    a previous orwell-owned install (a root-owned but world-writable file is not root-owned in
  #    any way that matters). -h / ! -type l: act on a symlink itself, never on its target.
  #    chown: a wrong owner or group, or a non-directory whose mode a chown changes (it clears setuid,
  #    and setgid when group-execute is set), so those end as before. chmod: exactly the entries
  #    `go-w,a+rX` would change: a group/other write bit, a missing read bit, a directory missing an
  #    execute bit, or a non-directory with some but not all execute bits.
  find "$app" -xdev \( "${prune[@]}" -false \) -prune -o \
    \( ! -uid "$ruid" -o ! -gid "$rgid" -o ! -type d \( -perm -4000 -o -perm -2010 \) \) -exec chown -h root:root {} + -false -o \
    ! -type l \( -perm /022 -o ! -perm -444 -o -type d ! -perm -111 -o ! -type d -perm /111 ! -perm -111 \) \
    -exec chmod go-w,a+rX {} + || return 1
  # 3. The writable dirs: the service user, recursively, entry by entry as `chown -R -h` did (no symlink
  #    followed, the same filter as above). A symlinked dir is left alone — never chowned through.
  for d in "${rw[@]}"; do
    [[ -d "$d" ]] || continue
    if [[ -L "$d" ]]; then echo "WARN: ${d} is a symlink — leaving its ownership alone" >&2; continue; fi
    find "$d" \( ! -uid "$uid" -o ! -gid "$gid" -o ! -type d \( -perm -4000 -o -perm -2010 \) \) -exec chown -h "$user":"$group" {} + || return 1
  done
}

if [[ "$(id -u)" -eq 0 ]]; then
  if id "$SVC_USER" >/dev/null 2>&1; then
    echo "==> settling ownership: code tree root-owned; ${SVC_USER}:${SVC_GROUP} owns data/, frontend/data, backups/"
    # Called directly (no `||`): inside an `||` list set -e is off for the whole function, so a failed
    # code-tree chown/chmod could be masked by a later successful one and the update would carry on with
    # service-writable scripts that root runs. An ownership failure aborts the update instead.
    if ! orwell_apply_ownership "$APP_DIR" "$SVC_USER" "$SVC_GROUP" "${DATA_DIR:-${APP_DIR}/data}"; then
      echo "ERROR: the ownership pass FAILED — refusing to continue with a code tree the service user may still write. Check ${APP_DIR} (chown/chmod errors above) and re-run." >&2
      exit 1
    fi
  else
    echo "WARN: service user '${SVC_USER}' not found — skipping ownership restore (set ORWELL_SERVICE_USER)"
  fi
fi


# Login health panel (ruling #21, 2026-06-11): greet interactive container shells with live
# health instead of a bare prompt. Time-bounded probes; guarded; can never block a login.
install -m 0755 "${APP_DIR}/deploy/orwell-login-panel.sh" /usr/local/bin/orwell-panel
if ! grep -qs 'orwell-panel' /etc/bash.bashrc; then
  cat >> /etc/bash.bashrc <<'PANEL'

# orwell login health panel (interactive shells only; guarded; never blocks)
case $- in *i*) [ -z "${ORWELL_PANEL_SHOWN:-}" ] && export ORWELL_PANEL_SHOWN=1 && /usr/local/bin/orwell-panel 2>/dev/null || true ;; esac
PANEL
fi

# Control-panel launcher: `orwell` opens the whiptail maintenance menu (deploy/orwell-menu.sh).
# Installed here too so a box provisioned before the menu existed gains it on its next update.
cat > /usr/local/bin/orwell <<LAUNCH
#!/usr/bin/env bash
exec bash "${APP_DIR}/deploy/orwell-menu.sh" "\$@"
LAUNCH
chmod 0755 /usr/local/bin/orwell

# `pct enter` minimal login shells omit /usr/local/bin from PATH, so `orwell` isn't found.
# Drop an idempotent profile.d snippet that ensures it's on PATH for login shells.
if [ ! -f /etc/profile.d/orwell-path.sh ]; then
  cat > /etc/profile.d/orwell-path.sh <<'PATHSH'
# orwell: ensure /usr/local/bin is on PATH (pct enter minimal login shells omit it)
case ":${PATH}:" in *:/usr/local/bin:*) ;; *) PATH="/usr/local/bin:${PATH}" ;; esac
PATHSH
  chmod 0644 /etc/profile.d/orwell-path.sh
fi

# Privileged UI port (<1024): reconcile the CAP_NET_BIND_SERVICE drop-in against the CURRENT
# ORWELL_PORT in data/.env (mirrors orwell-install.sh — the install may predate this fix, or the
# operator may have changed the port since). The hardened unit (E85) drops all capabilities, so
# without this a non-root uvicorn can never bind a port below 1024 and the FE crash-loops.
UI_PORT="$(sed -n 's/^ORWELL_PORT=//p' "$ENV_FILE" 2>/dev/null | tail -n1)"
UI_PORT="${UI_PORT:-8080}"
FRONTEND_DROPIN="/etc/systemd/system/${FRONTEND_SVC}.service.d/10-privileged-port.conf"
if [[ "$UI_PORT" =~ ^[0-9]+$ ]] && (( UI_PORT < 1024 )); then
  echo "==> ORWELL_PORT=${UI_PORT} is privileged (<1024): ensuring CAP_NET_BIND_SERVICE (drop-in)"
  mkdir -p "${FRONTEND_DROPIN%/*}"
  cat > "$FRONTEND_DROPIN" <<EOF
# Written by orwell-update.sh: ORWELL_PORT=${UI_PORT} is a privileged port (<1024).
# The base unit's empty CapabilityBoundingSet= is the audited default (E85); this grants the
# single capability a non-root bind below 1024 requires. Removed when the port moves >=1024.
[Service]
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
EOF
else
  rm -f "$FRONTEND_DROPIN"
fi

# ── FINDING #1 — reconcile the long-running service unit CONTENT + host log policy (mirrors
# orwell-install.sh's systemd_services() + log_management(), which run on EVERY install). The updater
# historically installed only the G19b ops-trigger units below and NEVER these — so a box provisioned
# before the backup timer or the DEPLOY-13/14 log policy existed got NO scheduled backups and NO log
# rotation, a silent slow disk-fill. Re-install them here, idempotently. Gated on the modern
# /opt/orwell layout — the SAME guard the ops-unit reconcile below uses — because the shipped units and
# logrotate config hard-code /opt/orwell; aiming them at a pre-rename /opt/bbai tree would be worse than
# absent, so a legacy box instead gets ONE warning that it is not fully reconciled.
BACKUP_TIMER_READY=0
if [[ "$APP_DIR" == "/opt/orwell" ]]; then
  # (a) Service + backup unit content — the exact `install -m 644` set from systemd_services() (no
  #     substitutions, same as install copies them). The engine/frontend units are picked up by the
  #     daemon-reload + the existing final restart below; the backup TIMER is enabled + restarted after
  #     the daemon-reload (see below), mirroring systemd_services().
  echo "==> reconciling engine/frontend/backup unit content from the checkout"
  # orwell-backup.service sandboxes with ReadWritePaths=/opt/orwell/backups; systemd fails the unit with
  # 226/NAMESPACE when that path is missing. install creates it, but a box provisioned before the backup
  # timer existed (reconciled only by this updater) never got it — so the nightly backup failed forever.
  # Mirrors orwell-install.sh (DEPLOY-9); idempotent. The unit's ExecStartPre= re-creates it if removed.
  mkdir -p "${APP_DIR}/backups"
  if id -u orwell >/dev/null 2>&1; then chown -h orwell:orwell "${APP_DIR}/backups"; fi
  install -m 644 "${APP_DIR}/deploy/systemd/orwell-engine.service"   /etc/systemd/system/orwell-engine.service
  install -m 644 "${APP_DIR}/deploy/systemd/orwell-frontend.service" /etc/systemd/system/orwell-frontend.service
  install -m 644 "${APP_DIR}/deploy/systemd/orwell-backup.service"   /etc/systemd/system/orwell-backup.service
  install -m 644 "${APP_DIR}/deploy/systemd/orwell-backup.timer"     /etc/systemd/system/orwell-backup.timer
  BACKUP_TIMER_READY=1

  # (b) Host log policy — the shipped logrotate config + a journald SystemMaxUse cap (mirrors
  #     log_management()). A box installed before DEPLOY-13/14 has neither → the five ops-*.log files
  #     and the two services' journals grow unbounded on the same disk. `install -m 644` overwrites the
  #     logrotate config idempotently; the journald drop-in is a full-file REWRITE (never an append), so
  #     a re-run is a no-op. SystemMaxUse is overridable via ORWELL_JOURNAL_MAX_USE, same as install.
  install -m 644 "${APP_DIR}/deploy/logrotate/orwell" /etc/logrotate.d/orwell
  ORWELL_JOURNAL_CAP="${ORWELL_JOURNAL_MAX_USE:-300M}"
  mkdir -p /etc/systemd/journald.conf.d
  JOURNALD_DROPIN="$(cat <<EOF
# Written by orwell-update.sh (DEPLOY-14, mirrors orwell-install.sh's log_management): cap persistent
# journal storage so orwell-engine / orwell-frontend's continuous logging can't slow-burn toward disk
# exhaustion on a small LXC disk. Override by editing this file and: systemctl restart systemd-journald
[Journal]
SystemMaxUse=${ORWELL_JOURNAL_CAP}
EOF
)"
  # ORW-398: restart journald only when the drop-in's content actually changed (a restart on every update is noise).
  if [[ ! -f /etc/systemd/journald.conf.d/orwell.conf ]] || [[ "$(cat /etc/systemd/journald.conf.d/orwell.conf)" != "$JOURNALD_DROPIN" ]]; then
    printf '%s\n' "$JOURNALD_DROPIN" > /etc/systemd/journald.conf.d/orwell.conf
    systemctl restart systemd-journald 2>/dev/null || true
  fi
else
  # Legacy /opt/bbai box: ONE warning (the shipped units + logrotate config hard-code /opt/orwell).
  echo "WARN: app dir is ${APP_DIR} — the shipped systemd/logrotate units hard-code /opt/orwell, so the"
  echo "      engine/frontend/backup unit content, host log rotation, and the journald cap are NOT"
  echo "      reconciled on this legacy box. It is not fully converged to a fresh install (no scheduled"
  echo "      backups, no log rotation) and should be rebuilt on the current layout (deploy/orwell.sh)."
fi

# G19b — the web-triggered-update seam: reconcile the ops trigger units from the fresh checkout
# (mirrors the drop-in reconcile above — the install may predate G19b, and the units must track
# the repo). The E85-hardened FE (User=orwell, no systemctl) requests an update by dropping the
# flag data/ops/update-requested; the root-side path unit consumes it and runs THIS script,
# output appended to data/ops-update.log — the data/*.log surface the admin status page tails
# live (G1b). Root-by-design: the WHY lives in the unit files' own comments. Legacy /opt/bbai
# boxes are skipped — the units hard-code the modern /opt/orwell layout, and units pointing at
# a pre-rename tree would be worse than absent.
OPS_UNITS_READY=0
if [[ "$APP_DIR" == "/opt/orwell" && -f "${APP_DIR}/deploy/systemd/orwell-ops-update.path" ]]; then
  install -m 644 "${APP_DIR}/deploy/systemd/orwell-ops-update.path"    /etc/systemd/system/orwell-ops-update.path
  install -m 644 "${APP_DIR}/deploy/systemd/orwell-ops-update.service" /etc/systemd/system/orwell-ops-update.service
  # OPS-RUN FIX (ops-run lane): also (re)install the FACTORY-RESET watcher units here. They are why
  # the admin "Factory Reset (OOBE)" button silently no-op'd: the feature shipped in the repo but a
  # box installed before it (and never re-provisioned) never had these units — so the FE fell back
  # to a detached Popen run as the unprivileged `orwell` user, which the script's root-guard aborts
  # before scrubbing anything. Installing them on EVERY update means deploying the update is what
  # wires the watcher up on existing boxes. Reconcile only when the units exist in the checkout.
  if [[ -f "${APP_DIR}/deploy/systemd/orwell-ops-factory-reset.path" ]]; then
    install -m 644 "${APP_DIR}/deploy/systemd/orwell-ops-factory-reset.path"    /etc/systemd/system/orwell-ops-factory-reset.path
    install -m 644 "${APP_DIR}/deploy/systemd/orwell-ops-factory-reset.service" /etc/systemd/system/orwell-ops-factory-reset.service
    touch "${APP_DIR}/data/ops-factory-reset.log"
    chmod 644 "${APP_DIR}/data/ops-factory-reset.log"
  fi
  # The flag dir is orwell-OWNED (the web tier writes the flag; root consumes it; the flag's
  # content is ignored — existence only) and the live log exists ahead of the first run,
  # FE-readable (the status page tails it). The log is touched, never truncated by a re-run.
  install -d -m 750 "${APP_DIR}/data/ops"
  if id -u orwell >/dev/null 2>&1; then chown -h orwell:orwell "${APP_DIR}/data/ops"; fi
  touch "${APP_DIR}/data/ops-update.log"
  chmod 644 "${APP_DIR}/data/ops-update.log"
  OPS_UNITS_READY=1
fi
# Combined Update + Reset trigger (admin "Update + Reset" button): reconcile its units too so a box
# installed before this tier gains the seam on its next update. Same G19b shape — the web tier
# drops data/ops/update-reset-requested, the root path unit runs orwell-update-reset.sh --yes,
# output appended to data/ops-update-reset.log (the status page tails it live).
OPS_UPDATE_RESET_READY=0
if [[ "$APP_DIR" == "/opt/orwell" && -f "${APP_DIR}/deploy/systemd/orwell-ops-update-reset.path" ]]; then
  install -m 644 "${APP_DIR}/deploy/systemd/orwell-ops-update-reset.path"    /etc/systemd/system/orwell-ops-update-reset.path
  install -m 644 "${APP_DIR}/deploy/systemd/orwell-ops-update-reset.service" /etc/systemd/system/orwell-ops-update-reset.service
  install -d -m 750 "${APP_DIR}/data/ops"
  if id -u orwell >/dev/null 2>&1; then chown -h orwell:orwell "${APP_DIR}/data/ops"; fi
  touch "${APP_DIR}/data/ops-update-reset.log"
  chmod 644 "${APP_DIR}/data/ops-update-reset.log"
  OPS_UPDATE_RESET_READY=1
fi
# Public-deployment trigger (admin "Connect to the internet" wizard, feature 0068): reconcile its
# units too so a box installed before this feature gains the seam on its next update. Same G19b
# shape — the web tier drops data/ops/public-deployment-requested, the root path unit runs
# orwell-ops-public-deployment.sh, output appended to data/ops-public-deployment.log.
OPS_PUBLIC_DEPLOYMENT_READY=0
if [[ "$APP_DIR" == "/opt/orwell" && -f "${APP_DIR}/deploy/systemd/orwell-ops-public-deployment.path" ]]; then
  install -m 644 "${APP_DIR}/deploy/systemd/orwell-ops-public-deployment.path"    /etc/systemd/system/orwell-ops-public-deployment.path
  install -m 644 "${APP_DIR}/deploy/systemd/orwell-ops-public-deployment.service" /etc/systemd/system/orwell-ops-public-deployment.service
  install -d -m 750 "${APP_DIR}/data/ops"
  if id -u orwell >/dev/null 2>&1; then chown -h orwell:orwell "${APP_DIR}/data/ops"; fi
  touch "${APP_DIR}/data/ops-public-deployment.log"
  chmod 644 "${APP_DIR}/data/ops-public-deployment.log"
  OPS_PUBLIC_DEPLOYMENT_READY=1
fi
# Local-HTTPS trigger (admin "Local HTTPS" card, feature 0074 / ADR 0014): reconcile its units too so
# a box installed before this feature gains the seam on its next update. Same G19b shape — the web tier
# drops data/ops/tls-requested, the root path unit runs orwell-ops-tls.sh, output appended to
# data/ops-tls.log.
OPS_TLS_READY=0
if [[ "$APP_DIR" == "/opt/orwell" && -f "${APP_DIR}/deploy/systemd/orwell-ops-tls.path" ]]; then
  install -m 644 "${APP_DIR}/deploy/systemd/orwell-ops-tls.path"    /etc/systemd/system/orwell-ops-tls.path
  install -m 644 "${APP_DIR}/deploy/systemd/orwell-ops-tls.service" /etc/systemd/system/orwell-ops-tls.service
  install -d -m 750 "${APP_DIR}/data/ops"
  if id -u orwell >/dev/null 2>&1; then chown -h orwell:orwell "${APP_DIR}/data/ops"; fi
  touch "${APP_DIR}/data/ops-tls.log"
  chmod 644 "${APP_DIR}/data/ops-tls.log"
  OPS_TLS_READY=1
fi
# ORW-1475: install (or take out) the in-place update drop-ins, exactly as orwell-install.sh does. With --no-restart nobody here can check the units come up, so none are added.
if type orwell_inplace_reconcile >/dev/null 2>&1 && [[ "$FRONTEND_SVC" == orwell-frontend ]]; then
  orwell_inplace_reconcile "$APP_DIR" "$ENV_FILE" "$([[ $NO_RESTART -eq 1 ]] && echo keep || true)"
fi
systemctl daemon-reload
# STALE-FLAG GUARD: a path unit (PathExists=) fires the moment it starts if its flag is already on disk.
# A flag dropped while a watcher was stopped would therefore run — for a reset, WIPE — at the first
# `enable --now` / `restart` below, at a time nobody chose. An active watcher consumes a flag within
# seconds (its ExecStartPre removes it), so a destructive flag still present after 2 minutes is stale:
# clear it BEFORE the watchers are (re)started. `rm -rf` so a directory planted at the flag path goes too.
# A flag is only pruned while ITS lane's service is not running: during a long Update + Reset run (this very
# script is its child) a follow-up request queued meanwhile is legitimate, however old it is by now.
if [[ "$APP_DIR" == "/opt/orwell" && -d "${APP_DIR}/data/ops" ]]; then
  for _lane in factory-reset update-reset; do
    if ! systemctl is-active --quiet "orwell-ops-${_lane}.service" 2>/dev/null; then
      find "${APP_DIR}/data/ops" -maxdepth 1 -name "${_lane}-requested" \
        -mmin +2 -exec rm -rf --one-file-system -- {} + 2>/dev/null || true
    fi
  done
fi
if [[ "$OPS_UNITS_READY" -eq 1 ]]; then
  # The ops TRIGGER is the path unit (its service is started by the watcher, never enabled).
  # `enable --now` no-ops when already running; the restart re-arms it with any fresh unit
  # config — restarting the PATH unit never touches a run already in flight (separate unit).
  systemctl enable --now orwell-ops-update.path
  systemctl restart orwell-ops-update.path
  # OPS-RUN FIX (ops-run lane): arm the factory-reset watcher too, so the admin OOBE button works.
  if [[ -f /etc/systemd/system/orwell-ops-factory-reset.path ]]; then
    systemctl enable --now orwell-ops-factory-reset.path
    systemctl restart orwell-ops-factory-reset.path
  fi
fi
if [[ "$OPS_UPDATE_RESET_READY" -eq 1 ]]; then
  systemctl enable --now orwell-ops-update-reset.path
  systemctl restart orwell-ops-update-reset.path
fi
if [[ "$OPS_PUBLIC_DEPLOYMENT_READY" -eq 1 ]]; then
  systemctl enable --now orwell-ops-public-deployment.path
  systemctl restart orwell-ops-public-deployment.path
fi
if [[ "$OPS_TLS_READY" -eq 1 ]]; then
  systemctl enable --now orwell-ops-tls.path
  systemctl restart orwell-ops-tls.path
fi
# FINDING #1 — arm the scheduled-backup timer now that daemon-reload has picked up the freshly
# reconciled unit (mirrors systemd_services()): enable the TIMER (never the .service — no [Install]).
# `enable --now` no-ops when already running; the restart just resets its next-fire countdown and
# does NOT run an out-of-schedule backup, so a re-run never triggers an extra snapshot. (The
# engine/frontend units are handled by the existing final restart below.)
if [[ "$BACKUP_TIMER_READY" -eq 1 ]]; then
  systemctl enable --now orwell-backup.timer
  systemctl restart orwell-backup.timer
fi

# ── COMMIT POINT — everything that can fail (build, deps, reconcile) has succeeded: record the
# rollback pair (previous SHA + its stamped dist) together, then disarm the revert. The restart below is
# deliberately OUTSIDE the revert: by here the new build is fully in place, and a unit that fails to
# restart is a service problem a code revert would not fix.
PHASE="recording the rollback pair"
commit_rollback_pair
UPDATE_ARMED=0
PHASE="stamping the release version (non-fatal)"
release_stamp || true
release_cleanup

# ORW-229: the update has committed — record what it installed (so the next update can skip what did not
# change), and put a freshly built /play live. Neither can fail the update.
PHASE="recording the install stamp + the /play swap (non-fatal)"
write_deps_stamp || echo "WARN: could not write ${DEPS_STAMP} — the next update reinstalls in full (harmless)"
swap_play_app || true

# ops-progress lane: terminal OK. Clear the trap before the success write so the EXIT trap can't
# re-stamp it. (The FE restart below can kill this very process if it is the FE — but the updater
# runs detached / under the root ops watcher, not under the FE unit, so it survives to here.)
if [[ "$NO_RESTART" -eq 1 ]]; then
  # --no-restart: the composed Update + Reset tier owns the SINGLE final restart, so the OOBE reset
  # that runs next will publish its own restart/OOBE-ready progress. Mark the update phase done.
  echo "==> --no-restart: build is in place but services were NOT restarted (the caller restarts)."
  ops_run_record 0   # ORW-1048: the success paths clear the EXIT trap, so they write the run record themselves
  trap - EXIT
  ! declare -F update_force_flag_clear >/dev/null || update_force_flag_clear "${APP_DIR%/}/data/ops"   # ORW-485
  ops_progress_done "updated — handing off to the reset for the final restart"
else
  # ORW-406: restart only what changed, and swap between turns.
  RESTART_SCOPE=both
  if type update_restart_scope >/dev/null 2>&1; then
    # Scope from what the services are RUNNING (the marker), not from the previous checkout.
    RESTART_SCOPE="$(update_scope_since_restart "$APP_DIR")"
  fi
  # ORW-241: a token minted into data/.env this run takes effect now: both services restart (or switch in place) and read it together.
  if [[ "${ENGINE_TOKEN_MINTED:-0}" == 1 ]]; then RESTART_SCOPE=both; fi
  # ORW-1475: first try to switch with the services up. Only a failed or impossible switch reaches the restart below.
  __SWITCHED=0
  if [[ $RESTART_ONLY -eq 0 && $FORCE_NOW -eq 0 ]] && type orwell_inplace_ready >/dev/null 2>&1; then
    if orwell_inplace_ready "$APP_DIR"; then
      ops_progress_step 4 "switching to the new build (the game stays up)"
      __sw_rc=0
      orwell_inplace_switch "$APP_DIR" "$ENV_FILE" "$RESTART_SCOPE" "$(! declare -F update_restarted_sha_read >/dev/null || update_restarted_sha_read)" || __sw_rc=$?
      case "$__sw_rc" in
        0) __SWITCHED=1 ;;
        4) __SWITCHED=1; __WATCH_FAILED=1 ;;   # ORW-1475: switched, then the new build's first real turn failed: put the previous build back below
      esac
    elif orwell_inplace_installed; then
      RESTART_SCOPE=both   # the drop-ins are new (or a unit is not under them yet): both units restart onto them
    fi
  fi
  if [[ $__SWITCHED -eq 0 ]]; then
    # ORW-406: --force still waits for the turn (bounded); only --force-now skips it.
    if type update_wait_for_no_turn >/dev/null 2>&1; then
      # The same directory the front end publishes to (frontend/src/turn_inflight.py: ORWELL_INFLIGHT_DIR, else its data dir); the service's .env is read when the updater's own environment lacks it.
      # Mirrors the front end's order: ORWELL_INFLIGHT_DIR, else ORWELL_DATA_DIR_FE (frontend/src/constants.py DATA_DIR), else its data dir.
      # Only the surrounding blanks and quotes come off the .env value: a path with a space inside stays whole.
      __envval() {
        local v="${!1:-}"
        [[ -n "$v" ]] || v="$(sed -n "s/^$1=[[:space:]]*//p" "$ENV_FILE" 2>/dev/null | tail -n1 || true)"
        v="${v%"${v##*[![:space:]]}"}"; v="${v#[\"\']}"; v="${v%[\"\']}"
        printf '%s' "$v"
      }
      INFLIGHT_DIR="$(__envval ORWELL_INFLIGHT_DIR)"
      [[ -n "$INFLIGHT_DIR" ]] || INFLIGHT_DIR="$(__envval ORWELL_DATA_DIR_FE)"
      # The helper sourced at the top may be the OLDER installed copy (a host-pushed first update runs the new script
      # against the pre-update /opt/orwell helper), whose one-argument form ignores $2. So --force-now is decided HERE, never left to the helper.
      # ORW-461: hold new turns FIRST, then wait for the ones already running. Without the hold a turn could start between the wait's "0 in flight" and the restart and be cut.
      # The hold is lifted after the restart and warm-up (or by the exit trap on any failure) and expires by itself if this script is killed. The helper may be the older installed
      # copy (a host-pushed first update), which has no hold: then the update runs as before.
      __HOLD_ON=0
      __cast_db="${UPDATE_LIVE_DB:-${ORWELL_FE_DATA_DIR:-${APP_DIR}/frontend/data}/app.db}"   # the cast marker sits beside the front end's database (cast-activity)
      # ORW-1475: the build above took minutes; a cast may have started meanwhile. A gap update never swaps under a cast: wait it out BEFORE holding turns (the player is not held while it waits).
      if [[ ${GAP:-0} -eq 1 ]] && type update_cast_in_progress >/dev/null 2>&1; then
        while update_cast_in_progress "$__cast_db"; do
          echo "==> a cast started while this update was built: waiting for it to finish (a cast is never cut by an update)"
          _update_defer_sleep "$(update_bound "${ORWELL_UPDATE_DEFER_POLL_SECONDS:-15}" 15 300)"
        done
      fi
      if [[ $FORCE_NOW -ne 1 ]] && declare -F update_turn_hold_begin >/dev/null; then
        # ORW-490: turn wait + warm-up wait + restart allowance, from the same shared clamp the waits use (the page's HOLD_MAX_WAIT_MS must stay at or above the maximum, 750 s)
        __hold="$(update_hold_seconds 2>/dev/null || echo 450)"
        __HOLD_ON=1
        update_turn_hold_begin "$__hold" || true
        # A cast that started in the instant before the hold (its marker is touched as the work begins): let the turns through and wait for it, then hold again.
        if [[ ${GAP:-0} -eq 1 ]] && type update_cast_in_progress >/dev/null 2>&1; then
          while update_cast_in_progress "$__cast_db"; do
            echo "==> a cast started as the swap began: releasing the hold and waiting for it to finish"
            update_turn_hold_end
            _update_defer_sleep "$(update_bound "${ORWELL_UPDATE_DEFER_POLL_SECONDS:-15}" 15 300)"
            update_turn_hold_begin "$__hold" || true
          done
        fi
      fi
      if [[ $FORCE_NOW -eq 1 ]]; then
        echo "==> --force-now: not waiting for an in-flight turn (a turn may be cut)."
      else
        update_wait_for_no_turn "${INFLIGHT_DIR:-${ORWELL_FE_DATA_DIR:-${APP_DIR}/frontend/data}}/turns-in-flight" "$FORCE_NOW"
      fi
    fi
    ops_progress_step 4 "restarting services"
    if [[ "$RESTART_SCOPE" == frontend ]]; then
      echo "==> restart ${FRONTEND_SVC} only (the engine is unchanged)"
      systemctl restart "$FRONTEND_SVC"
    else
      echo "==> restart services (${ENGINE_SVC}, ${FRONTEND_SVC})"
      systemctl restart "$ENGINE_SVC" "$FRONTEND_SVC"
    fi
  fi
  type update_restarted_sha_write >/dev/null 2>&1 && update_restarted_sha_write "$(git -C "$APP_DIR" rev-parse HEAD)"
  if [[ $__SWITCHED -eq 0 ]]; then   # after a restart only: a switch checked the new pair before it moved the game to it
    # ORW-1475: units under the slot process must come up, else the drop-ins come out and the plain units restart.
    ! declare -F orwell_inplace_verify_or_remove >/dev/null || orwell_inplace_verify_or_remove "$APP_DIR" || echo "WARN: the in-place check could not restart the services; run: systemctl restart ${ENGINE_SVC} ${FRONTEND_SVC}"
    # ORW-406 slice 3: warm before reporting complete (bounded; a timeout is logged and never fails the update).
    if type update_wait_for_warm >/dev/null 2>&1; then
      WARM_ENG_PORT="$(sed -n 's/^ORWELL_ENGINE_PORT=//p' "$ENV_FILE" 2>/dev/null | tail -n1 | tr -d '"'"'"' ')"
      WARM_FE_PORT="$(sed -n 's/^ORWELL_PORT=//p' "$ENV_FILE" 2>/dev/null | tail -n1 | tr -d '"'"'"' ')"
      [[ "$WARM_ENG_PORT" =~ ^[0-9]+$ ]] || WARM_ENG_PORT=8765
      ops_progress_step 4 "warming the new build" 2>/dev/null || true
      update_wait_for_warm "http://127.0.0.1:${WARM_ENG_PORT}/health" \
        "${WARM_FE_PORT:+http://127.0.0.1:${WARM_FE_PORT}/api/orwell/health}" "${APP_DIR}/data/ops-update.log" \
        "$(! declare -F update_probe_host >/dev/null || update_probe_host "${ALLOWED_HOSTS:-$(sed -n 's/^ALLOWED_HOSTS=//p' "$ENV_FILE" 2>/dev/null | tail -n1 || true)}")" || true
    fi
    [[ "${__HOLD_ON:-0}" != 1 ]] || { ! declare -F update_turn_hold_end >/dev/null || update_turn_hold_end; }   # ORW-461: the new build is warm: let the held turns through
  fi
  ops_run_record 0   # ORW-1048: see the --no-restart branch
  trap - EXIT
  ! declare -F update_force_flag_clear >/dev/null || update_force_flag_clear "${APP_DIR%/}/data/ops"   # ORW-485
  [[ "${__WATCH_FAILED:-0}" -ne 1 ]] || watch_failed_roll_back   # ORW-1475: does not return
  if [[ $__SWITCHED -eq 1 ]]; then ops_progress_done "updated — switched with the game up"; else ops_progress_done "updated — services restarting"; fi
fi
echo "==> update complete ($(git -C "$APP_DIR" rev-parse --short HEAD)); previous build kept for --rollback."

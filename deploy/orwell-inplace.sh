# shellcheck shell=bash
#
# orwell — update in place (ORW-1475). Sourced by orwell-update.sh, orwell-install.sh and orwell-doctor.sh; NOT executed.
#
# The two systemd drop-ins (deploy/systemd/orwell-{engine,frontend}.service.d/20-inplace.conf) make each unit run deploy/orwell_slot.py, so an update can start the new
# engine + front end beside the running ones and move the game over between turns (deploy/orwell_switch.py). install and update both call orwell_inplace_reconcile, so
# an existing box gets exactly what a new one has. Every failure here ends on the old path: restart the units (or, if the slot layout itself does not come up, take the
# drop-ins out and restart the plain units).
#
# Staged rollout. An explicit ORWELL_UPDATE_INPLACE (environment or data/.env) always wins: 1 on, 0 off. Unset, it is ON only on a development machine (the machine's own
# short host name contains "dev") and OFF everywhere else, including the installer's default name. Neither install nor update writes the setting. Off takes any
# drop-ins out. `orwell-update.sh --restart` restarts once without turning it off.
# ships-off: ORW-1475 staged rollout (dev first: several deploys and a practice day); the default turns on in a later dated change, proposed 12-15.
# ORWELL_SYSTEMD_DIR / ORWELL_INPLACE_APP_DIR are test seams.

ORWELL_INPLACE_UNITS=(orwell-engine orwell-frontend)

_inplace_systemd_dir() { printf '%s' "${ORWELL_SYSTEMD_DIR:-/etc/systemd/system}"; }
# <unit>: that unit's in-place drop-in. The `:?` guards stop the shell rather than ever naming a path from an empty part.
_inplace_dropin() {
  local dir unit="$1"
  dir="$(_inplace_systemd_dir)"
  printf '%s/%s.service.d/20-inplace.conf' "${dir:?}" "${unit:?}"
}
_inplace_env_value() {   # <key> <env file>: the environment wins, then the file
  local v="${!1:-}"
  [[ -n "$v" ]] || v="$(sed -n "s/^$1=[[:space:]]*//p" "$2" 2>/dev/null | tail -n1 || true)"
  v="${v%"${v##*[![:space:]]}"}"; v="${v#[\"\']}"; v="${v%[\"\']}"
  printf '%s' "$v"
}

# <env file>: is in-place updating switched on here? Prints why not.
orwell_inplace_enabled() {
  local v host
  v="$(_inplace_env_value ORWELL_UPDATE_INPLACE "$1" | tr '[:upper:]' '[:lower:]')"
  case "$v" in
    1|true|yes|on) return 0 ;;
    '') ;;
    *) echo "ORWELL_UPDATE_INPLACE is off"; return 1 ;;
  esac
  host="$(uname -n 2>/dev/null | tr '[:upper:]' '[:lower:]' || true)"
  [[ "${host%%.*}" == *dev* ]] && return 0
  echo "ORWELL_UPDATE_INPLACE is unset and this is not a development machine"
  return 1
}

# <app dir> <env file>: should this install update in place? Prints the reason when not.
orwell_inplace_wanted() {
  local app="${1%/}" envf="$2" u dir f
  [[ "$app" == "${ORWELL_INPLACE_APP_DIR:-/opt/orwell}" ]] || { echo "the units are written for ${ORWELL_INPLACE_APP_DIR:-/opt/orwell}, this install is ${app}"; return 1; }
  orwell_inplace_enabled "$envf" || return 1
  for f in deploy/orwell_slot.py deploy/orwell_switch.py frontend/orwell_serve.py frontend/src/fe_serve.py; do
    [[ -f "${app}/${f}" ]] || { echo "this build has no ${f}"; return 1; }
  done
  command -v python3 >/dev/null 2>&1 || { echo "python3 is not installed"; return 1; }
  dir="$(_inplace_systemd_dir)"
  for u in "${ORWELL_INPLACE_UNITS[@]}"; do
    [[ -f "${app}/deploy/systemd/${u}.service.d/20-inplace.conf" ]] || { echo "this build has no drop-in for ${u}"; return 1; }
    for f in "${dir}/${u}.service.d/"*.conf; do   # an operator's own ExecStart override (another proxy address, TLS flags) is never replaced
      [[ -f "$f" && "${f##*/}" != 20-inplace.conf ]] || continue
      ! grep -q '^[[:space:]]*ExecStart=' "$f" || { echo "${f} sets its own ExecStart"; return 1; }
    done
  done
  return 0
}

orwell_inplace_installed() {
  local u
  for u in "${ORWELL_INPLACE_UNITS[@]}"; do [[ -f "$(_inplace_dropin "$u")" ]] || return 1; done
}

# Take both drop-ins out (the two files this library installs, nothing else).
orwell_inplace_remove() {
  local u f
  for u in "${ORWELL_INPLACE_UNITS[@]}"; do
    f="$(_inplace_dropin "$u")"
    [[ ! -f "$f" ]] || unlink "$f"
  done
}

# <app dir> <env file> [keep]: install the drop-ins when wanted, take them out when not. The caller runs daemon-reload. With "keep", never add them (a caller that
# cannot check afterwards that the units came up).
orwell_inplace_reconcile() {
  local app="${1%/}" envf="$2" mode="${3:-}" why u f
  if why="$(orwell_inplace_wanted "$app" "$envf")"; then
    [[ "$mode" != keep ]] || orwell_inplace_installed || return 0
    orwell_inplace_installed || echo "==> in-place updates: installing the unit drop-ins (this update still restarts once; later ones switch with the game up)"
    for u in "${ORWELL_INPLACE_UNITS[@]}"; do
      f="$(_inplace_dropin "$u")"
      mkdir -p "${f%/*}" && install -m 644 "${app}/deploy/systemd/${u}.service.d/20-inplace.conf" "$f" \
        || { echo "WARN: could not install the ${u} drop-in; updates restart the services"; orwell_inplace_remove; return 0; }
    done
  else
    for u in "${ORWELL_INPLACE_UNITS[@]}"; do
      [[ -f "$(_inplace_dropin "$u")" ]] || continue
      echo "==> in-place updates off (${why}): taking the unit drop-ins out"
      orwell_inplace_remove
      break
    done
  fi
  return 0
}

# <app dir>: both units run the slot process and their programs answer.
orwell_inplace_ready() {
  local app="${1%/}" envf="${1%/}/data/.env"
  orwell_inplace_installed && [[ -f "${app}/deploy/orwell_switch.py" ]] || return 1
  timeout 30 python3 "${app}/deploy/orwell_switch.py" check --allowed-hosts "$(_inplace_env_value ALLOWED_HOSTS "$envf")" >/dev/null 2>&1
}

# <app dir> <env file> <both|frontend> <running sha>: move the game to the new build with the services up. Returns 0 done, 1 not done (the old pair is still serving).
orwell_inplace_switch() {
  local app="${1%/}" envf="$2" scope="$3" from="$4" out cast run
  run="${ORWELL_RUN_DIR:-/run/orwell}"
  cast="${ORWELL_UPDATE_CAST_ACTIVE_SECONDS:-120}"; [[ "$cast" =~ ^[0-9]{1,4}$ ]] || cast=120
  if declare -F _update_run_dir_ready >/dev/null; then _update_run_dir_ready || return 1; fi
  echo "==> switching to the new build with the game up (${scope}): the new pair starts beside the running one, then takes over between turns"
  local rc=0 watch="${ORWELL_UPDATE_WATCH_SECONDS:-60}"; [[ "$watch" =~ ^[0-9]{1,4}$ ]] || watch=60
  out="$(python3 "${app}/deploy/orwell_switch.py" switch --scope "$scope" --run-dir "$run" --app-dir "$app" --from-sha "$from" \
        --cast-active "$cast" --watch-seconds "$watch" --allowed-hosts "$(_inplace_env_value ALLOWED_HOSTS "$envf")")" || rc=$?
  if (( rc == 0 )); then
    echo "==> switched with the services up: ${out}"
    return 0
  fi
  if (( rc == 4 )); then   # switched, then the new build's first real turn failed: not a fall-back to a restart, the caller puts the previous build back
    echo "WARN: switched, but the new build's first real turn failed: ${out}"
    return 4
  fi
  echo "WARN: the in-place switch did not happen: ${out}"
  echo "      Falling back to the gap update (restart between turns)."
  return 1
}

# <app dir>: after a restart, a unit that runs the slot process must come up. If it does not, take the drop-ins out and restart the plain units.
orwell_inplace_verify_or_remove() {
  local app="${1%/}" end
  orwell_inplace_installed || return 0
  local secs="${ORWELL_INPLACE_VERIFY_SECONDS:-120}"; [[ "$secs" =~ ^[0-9]{1,4}$ ]] || secs=120
  end=$(( $(date +%s) + secs ))
  while :; do
    if orwell_inplace_ready "$app"; then echo "==> in-place updates ready: the next update switches with the game up"; return 0; fi
    (( $(date +%s) < end )) || break
    sleep 2
  done
  echo "WARN: the services did not come up under the in-place slot process within ${secs}s: taking its drop-ins out and restarting the plain units"
  orwell_inplace_remove
  systemctl daemon-reload || true
  systemctl reset-failed "${ORWELL_INPLACE_UNITS[@]}" 2>/dev/null || true
  systemctl restart "${ORWELL_INPLACE_UNITS[@]}"
}

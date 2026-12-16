#!/usr/bin/env bash
# ORW-1674: a local stack for proving the L3 harness end to end with NO real model and no spend: the engine, a fake OpenAI-compatible narrator (stub_narrator.py) and the
# front end WITH its own auth on, one registered test account, a started game bound to it. Plays nothing; live_full.py --creds (or l3_season.sh) does that.
#   scripts/live-run/l3_stub_stack.sh up   STACK_DIR      boot and prepare; writes STACK_DIR/creds.json (a test account that exists only on this stack) and prints STACK READY
#   scripts/live-run/l3_stub_stack.sh down STACK_DIR      stop by PID file (never by a pattern)
# Ports: engine 18801, stub model 18802, front end 18803 (override with L3_ENGINE_PORT / L3_STUB_PORT / L3_FE_PORT). Run from a CHECKOUT that has been built (npm run build) and has
# the front-end venv or python3 with the front-end requirements; the front end's own data dir (frontend/data, git-ignored) is WIPED on `up`.
set -uo pipefail
ACT=${1:?up|down}; ST=${2:?STACK_DIR}
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
EP=${L3_ENGINE_PORT:-18801}; SP=${L3_STUB_PORT:-18802}; FP=${L3_FE_PORT:-18803}
PY=${L3_PY:-$ROOT/frontend/.venv/bin/python3}; [ -x "$PY" ] || PY=python3
stop_pid() { local f="${ST:?}/${1:?}.pid"; if [ -f "$f" ]; then kill "$(cat "$f")" 2>/dev/null; rm -f -- "$f"; fi; }
if [ "$ACT" = down ]; then for p in fe stub engine; do stop_pid $p; done; echo "STACK DOWN"; exit 0; fi
for p in $EP $SP $FP; do ss -ltn | grep -q ":$p\b" && { echo "STACK COULD-NOT-START: port $p busy"; exit 2; }; done
[ -f "${ROOT:?}/dist/main.js" ] || { echo "STACK COULD-NOT-START: run npm run build first"; exit 2; }
rm -rf -- "${ST:?}"; mkdir -p "$ST/engine" "$ST/fe"; rm -rf -- "${ROOT:?}/frontend/data"; mkdir -p "$ROOT/frontend/data"
TOK=stub-$$-$RANDOM; PW="stub-$RANDOM-$RANDOM-pw"
# each server is `exec`ed inside its own subshell, so the PID written is the server's own (a `cd && VAR=1 cmd &` chain would record the wrapper and `down` would leave the server up)
( cd "$ROOT" && export ORWELL_ENGINE_PORT=$EP ORWELL_DATA_DIR="$ST/engine" ORWELL_ENGINE_TOKEN=$TOK && exec node dist/main.js ) > "$ST/engine.log" 2>&1 &
echo $! > "$ST/engine.pid"
( exec "$PY" "$ROOT/scripts/live-run/stub_narrator.py" --port $SP ) > "$ST/stub.log" 2>&1 &
echo $! > "$ST/stub.pid"
( cd "$ROOT/frontend" && export DATA_DIR="$ST/fe" ORWELL_ENGINE_MCP_URL=http://127.0.0.1:$EP ORWELL_ENGINE_TOKEN=$TOK ORWELL_ENRICHMENT_POLICY=soft && exec "$PY" -m uvicorn app:app --host 127.0.0.1 --port $FP ) > "$ST/fe.log" 2>&1 &
echo $! > "$ST/fe.pid"
B=http://127.0.0.1:$FP
for _ in $(seq 1 240); do curl -fsS "$B/openapi.json" >/dev/null 2>&1 && break; sleep 0.5; done
curl -fsS "$B/openapi.json" >/dev/null 2>&1 || { echo "STACK COULD-NOT-START: the front end did not boot ($ST/fe.log)"; "$0" down "$ST" >/dev/null; exit 2; }
J="$ST/jar"; H='content-type: application/json'
curl -fsS -c "$J" -X POST "$B/api/auth/setup" -H "$H" -d "{\"username\":\"stubplayer\",\"password\":\"$PW\"}" >/dev/null \
  || { echo "STACK COULD-NOT-START: account setup failed"; "$0" down "$ST" >/dev/null; exit 2; }
curl -fsS -b "$J" -c "$J" -X POST "$B/api/auth/login" -H "$H" -d "{\"username\":\"stubplayer\",\"password\":\"$PW\",\"remember\":false}" >/dev/null
EID=$(curl -fsS -b "$J" -X POST "$B/api/model-endpoints" -F base_url=http://127.0.0.1:$SP/v1 -F name=stub -F skip_probe=true -F supports_tools=true | "$PY" -c "import sys,json;print(json.load(sys.stdin)['id'])")
"$PY" - "$ROOT/frontend/data/settings.json" "$EID" <<'P'
import json, sys
f, eid = sys.argv[1], sys.argv[2]
d = json.load(open(f))
d.update(default_model="stub-narrator", default_endpoint_id=eid, utility_model="stub-narrator", utility_endpoint_id=eid, image_gen_enabled=False)
json.dump(d, open(f, "w"))
P
curl -fsS -b "$J" -X POST "$B/api/orwell/new-game" -H "$H" -d '{"playerName":"Stub Player","confirm":true}' >/dev/null || { echo "STACK COULD-NOT-START: new-game failed"; "$0" down "$ST" >/dev/null; exit 2; }
SID=$(curl -fsS -b "$J" -X POST "$B/api/session" -F name="Season 1" -F endpoint_id="$EID" -F model=stub-narrator -F skip_validation=true | "$PY" -c "import sys,json;print(json.load(sys.stdin)['id'])")
curl -fsS -b "$J" -X POST "$B/api/orwell/game-session" -H "$H" -d "{\"sessionId\":\"$SID\"}" >/dev/null
( umask 077; printf '{"server":"%s","username":"stubplayer","password":"%s"}\n' "$B" "$PW" > "$ST/creds.json" )
echo "STACK READY $B creds=$ST/creds.json fe-data=$ROOT/frontend/data llm-io=$ST/fe/llm-io.jsonl"

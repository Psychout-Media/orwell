# Front-end API contract (the `/play` React app)

Status: re-verified against main 835fe0b49 on 2026-12-04 (ORW-1331 M0). Owner: front-end lane. Change by PR only; a
back-end PR that changes a shape listed here updates this file in the same PR.

The new front end (`frontend/web/`, served at `/play`) uses only the existing routes below and the game WebSocket.
It adds no server behaviour; the one server file it adds is the static route of section 6. Everything is same-origin
and rides the session cookie (`credentials: 'same-origin'`).

What changed since the 2026-11-06 version (why M0 re-verified it):

| Then (fe/web-mvp) | Now (main) | Source |
|---|---|---|
| turns over `POST /api/chat_stream` (SSE) | the game build refuses it with `426 {"error":"ws-only"}`; turns go over the WebSocket `turn` frame | ADR 0017 amendment 2026-11-12 (ORW-44), `chat_routes.py` `_game_build_ws_only` |
| resume over `GET /api/chat/resume/{id}` | refused `426` in the game build; the socket's `subscribe{ch:"chat",fromSeq}` replays then tails | same |
| no mirror (single window, no socket) | the two-window mirror IS the socket: both windows subscribe the same canonical session | ADR 0012, 0017 |
| reply streams token by token | game turns are held until checked: one whole `delta` just before `metrics` | ADR 0023 principle 9, ORW-1235 `_HeldReply` |
| browser scrubs machinery sentences and planning preambles | the game build renders exactly what the server delivered; the browser only redacts raw `npc:<id>` and folds an explicit `Thinking:` label | ORW-1361 (#3614) |
| `/api/orwell/state` carries `whereabouts` and `pending` | `/state` is a closed shape without them; the HUD and decision card read `/api/orwell/status`, the room strip reads `/api/orwell/whereabouts` | ORW-707, ORW-733, ORW-768 (`orwell_routes.py` `_BROWSER_*_SHAPE`) |
| `/api/history/{id}` unpaginated | pages with `after_seq`, `before_seq`, `limit` | `history_routes.py` `page_history` |
| `/play` served whenever built | `/play` is dark unless `ORWELL_PLAY_UI=1`; the prod updater already builds `frontend/web` (ORW-229) | section 6 |

## 1. Auth

| | |
|---|---|
| Page | `GET /play` is behind the normal auth middleware. No cookie: `302 /login` (same as `/`). |
| API | any `/api/*` 401 flips the store to `auth = 'loggedOut'`; the app shows a "Sign in" screen (link to `/login`). The game is saved server-side; nothing is lost. |
| Socket | `GET /api/ws/session` (upgrade). Cookie-authenticated by the route itself; a foreign `Origin` or no user is closed `1008` before accept. Per-user isolation: `hello` is owner-guarded (`_ws_owns`), a non-owned id gets `error{forbidden}` and the socket closes. |

## 2. REST reads (Vault-free closed shapes; a key not named in `orwell_routes.py` never reaches the browser)

| Endpoint | Used for | Shape the app reads |
|---|---|---|
| `GET /api/orwell/game-session` | the canonical game chat id on load (ADR 0008/0012) | `{ sessionId: string \| null }`. `null` = no started game: the app shows onboarding (M3) or a link to the classic UI. |
| `GET /api/history/{id}[?after_seq=N&limit=L]` | the transcript, and every reconcile | `{ history: [{ role, content, id?, seq?, metadata }] }`. Fields used: `id`/`metadata._db_id`, `seq`/`metadata._seq`, `metadata.client_msg_id`, `metadata.game_moment`. Only `user` and `assistant` rows render; housekeeping prompts (`isSkippableUserPrompt` list) are skipped; empty assistant rows never render. Order is `seq`. Reconcile reads `after_seq=<highest seq held>`. |
| `GET /api/orwell/status` | HUD (week, phase, timeOfDay, dayNumber, earlyMorning, hoh, nominees, veto, winner, finished, lastEviction), season bar, the decision card's `pending`, `beatSeq`, `castingHouse` | `_BROWSER_STATUS_SHAPE`; `pending` is `_CARD` (kind, prompt/text, pick, binding, round, options, stillIn, appeals, juror, finalist, jurorBrief, evictee, offer, ceremony). |
| `GET /api/orwell/whereabouts` | room strip and presence: room, roomNames, zone, present[id,name,tell], nearby, tracked, conspicuous, privateTalk.with | `_BROWSER_WHEREABOUTS_SHAPE`; `unavailable: true` hides the strip. |
| `GET /api/orwell/state` | cast wall (`house[]`), the player, asleep/awake, the player's own deals | `_BROWSER_STATE_SHAPE` (no whereabouts, no pending). |
| `GET /api/orwell/roster` | names and portraits for faces and tap-a-name | `{ roster: [{ id, name, status, isPlayer, portrait }] }` |
| `GET /api/orwell/dossier/{id}`, `/portrait/{id}`, `/recap`, `/finale`, `/retrospective`, `/hall-of-fame`, `/season`, `/knowledge`, `/layout` | dossier, portraits, finale, retrospective, new season, hall of fame, layout (M2/M3) | their closed shapes in `orwell_routes.py`; each screen's PR names the keys it reads here. |
| `POST /api/orwell/new-game`, `/next-season`, `/conclude-season`, `/diary-room`, `/ceremony-continue`, `/self-eviction/*`, `/spectator/raise`, `/game-session` | onboarding, season flow, diary room (M2/M3) | existing bodies, as the classic screen sends them; each screen's PR copies the classic call and cites it. |

The state edges (section 3.4) replace every timer: on an edge the app re-reads `/status` (always), `/whereabouts`
(always) and `/state` + `/roster` only when the cast signature (`id:status` of `house`) changed. One read of each in
flight at a time; a slow 60 s safety-net read stays while the socket is up.

## 3. The game WebSocket (`/api/ws/session`, protocol 1)

Frames are JSON objects `{t, ch?, cid?, seq?, d}`. Up-frames that expect an answer carry a client `cid`; the answer
(`ack` or `error`) echoes it. Source of truth: `frontend/routes/ws_routes.py` `ws_session`; the classic client is
`frontend/static/js/orwellWs.js`. `/play` speaks the same protocol, so a classic window and a `/play` window on the same
game mirror each other (ADR 0012, F5).

### 3.1 Handshake

```
-> {"t":"hello","cid":"c1","d":{"perTabId":"<session id>","protocol":1}}
<- {"t":"ack","cid":"c1","d":{"canonicalId":"<id>","adopted":false,"beatSeq":118,"live":true,"build":"<sha>"}}
```

`perTabId` is the session id from `GET /api/orwell/game-session` (or, before a game is started, the casting chat's id).
The server derives the branch: not started = the per-tab id; started = the first-writer-wins bound live id
(`adopted:true` when it differs). `live:false` = no live session: show the reconnect state, subscribe nothing.
`build` changing between two acks means a deploy restart, not a plain drop. Errors: `bad-request` (no perTabId),
`forbidden` (not yours; the socket closes). No subscribe before this ack (`not-bound`).

### 3.2 Subscribe

```
-> {"t":"subscribe","ch":"chat","cid":"c2","d":{"fromSeq":0}}
<- {"t":"ack","ch":"chat","cid":"c2","d":{"fromSeq":0,"headSeq":41,"hasRun":true,"runId":"r-9","running":true}}
<- {"t":"event","ch":"chat","seq":0,"d":{...}}   ... replay seq 0..headSeq, then the live tail, contiguous
-> {"t":"subscribe","ch":"state","cid":"c3","d":{}}     (no ack; edges follow)
-> {"t":"subscribe","ch":"hud","cid":"c4","d":{}}
-> {"t":"subscribe","ch":"layout","cid":"c5","d":{}}    (M2; ack {"subscribed":true})
```

`hasRun:false` = no buffered run: load history normally. `running:false` with `hasRun:true` = a finished but
buffered run (180 s grace): it replays straight to its reply. `running:true` = a reply is being written: show the
waiting state from this flag (with the hold on there is no delta to learn it from; ORW-1235). The frame `seq` is
the run buffer index; the reconnect cursor is the highest `seq` applied + 1 (ADR 0017 replay-then-tail). Errors:
`bad-cursor`, `unknown-channel`, `not-bound`, `forbidden`.

### 3.3 A turn

```
-> {"t":"turn","ch":"chat","cid":"c6","d":{"message":"I wave hello","clientMsgId":"c-<uuid>","expectedBeatSeq":118,"attachments":[],"mode":"agent"}}
<- {"t":"ack","ch":"chat","cid":"c6","d":{"accepted":true,"beatSeq":118,"runId":"r-10"}}
<- {"t":"state","ch":"state","d":{"beatSeq":118,"reason":"run-started","runId":"r-10"}}
<- {"t":"event","ch":"chat","seq":N,"d":<chat_stream payload>} ...
```

* `clientMsgId` is minted once per message and reused on every re-send. The server is idempotent on it: a re-send
  of a running turn is acked `{"accepted":true,"duplicate":true,"runId":...}` (tail the run already going); a
  re-send of a stored turn is acked `{"duplicate":true,"finished":true,"sessionId","messageId","seq","reply":{id,seq}|null}`
  and starts nothing (ORW-941, ORW-1223).
* A turn is never refused for a stale `expectedBeatSeq` (advisory; ORW-941). Refusals: `update-holding`
  (`retryAfterMs`, `untilMs`: an update holds new turns; nothing was written; re-send the same clientMsgId after
  `retryAfterMs`, ORW-461), `turn-failed`, `turn-relay-unwired`, `not-bound`, `forbidden`.
* The sender's own turn and a mirror window's view are the SAME `event` frames on the `chat` channel; the sender
  gets no inline stream on its `cid`. A window that is not subscribed to `chat` when `run-started` arrives
  subscribes `{fromSeq:0}` for that run (`runId` tells a replayed edge for a run already rendered from a new one).

### 3.4 What a turn's `event` frames carry (`d` is the unchanged `chat_stream` body)

Common to both hold settings, in order:

| `d` | meaning | `/play` action |
|---|---|---|
| `{"type":"user_message","id","seq","clientMsgId"}` | the player's line is stored | adopt the optimistic row: server id + seq, state `sent`; the outbox item is released |
| `{"type":"tool_start"\|"tool_output"\|"tool_progress"\|"agent_step"\|"status", ...}` | the house is working | the waiting label ("The house is moving", tool-beat label) until the reply text |
| `{"delta":"...","thinking":true}` | reasoning (streams live even when the reply is held) | reasoning buffer only; never painted in the game build |
| `{"type":"orwell_pending","pending":{...}}` | a decision is now open | set the card now, not at the next read |
| `{"type":"narrator_paused","reason":"outage"\|"account","message":"..."}` | the narrator is down or the account is out | render the pause line; no reply follows; the composer stays usable |
| `{"type":"metrics","data":{...}}` | turn timing | ignored (the held delta comes just before it) |
| `{"type":"message_saved","id","ts","moment"}` | the reply row is stored | the live reply becomes a stored row with this id |
| `{"done":true,"runId":"r-10"}` (the server maps `data: [DONE]` to this) | the run is over | settle: commit, then reconcile `history?after_seq=` |
| `{"event":"error","error","status","terminal"}` (an SSE `event: error`, tagged by `_sse_to_payload`) | the turn failed | the turn shows a visible error with Retry (same clientMsgId) |
| `{"type":"keepalive"}` | still working | keep the waiting state; reset the stall timer |
| `canonical_session`, `orwell_narrator`, `model_*`, `doc_*`, `research_*`, `web_sources`, `truncated`, `rounds_exhausted`, `ui_control` | other | ignored |

**Hold on (`game_hold_until_checked`, the default for game turns; casting only from its finalize, ORW-1351):**
there is no "held" message. While the reply is held the wire carries `{"type":"keepalive"}` about every 2 s plus the
tool and `agent_step` events above. The whole checked reply arrives as exactly ONE `{"delta":"<whole reply>"}`
(no `thinking` field), immediately before `metrics` (or before `[DONE]` when a turn has no metrics), then
`message_saved` and `[DONE]`. A rewrite, a cut or the engine's plain line is applied on the server before that delta;
nothing on the wire marks it. A game reply is never empty (an empty hold becomes the plain line), except a
`narrator_paused` turn. Source: `_HeldReply` in `frontend/src/agent_loop.py`; BDD Auditor's answer on ORW-1468,
2026-12-04T05:57Z.

**Hold off (a supported setting), casting before its finalize, and chat outside a game:** prose streams as many
`{"delta":"..."}` pieces in the classic way. A correction after the fact comes as
`{"type":"realign_body","text":"..."}` (or `"beat"`), which replaces the bubble's body (classic `chat.js`
`realign_body` handler).

`/play` therefore renders prose only from non-thinking deltas, keeps one reply buffer per run, treats the first
delta of a held turn as the whole reply, handles `realign_body` in both modes, and never rewrites text it has
already shown except by an explicit `realign_body`.

The waiting state (Kevin, 2026-12-01: "no indicator of progress or error status on anything"): from the send until
the first non-thinking delta the bubble shows a visible "checking the scene" state that names how long it has been
waiting; tool beats update its label. If `[DONE]` or the run's end arrives with no reply and no `narrator_paused`,
or the socket stays down past the reconnect budget, the turn shows an error with Retry. Backend item B1 (ORW-1331;
Ryne's team said yes at 06:13Z 2026-12-04 and the BDD Auditor builds it): a `{"type":"held"}` event when the hold
starts and a `{"type":"held_end","redo":N,"fallback":bool}` event before the delta, so the page can say "rewriting"
honestly instead of inferring it. `/play` uses them when present and falls back to keepalives without them.

### 3.5 Decisions

```
-> {"t":"decision","ch":"chat","cid":"c7","d":{"kind":"nominations","choice":["npc:3","npc:7"],"expectedBeatSeq":119,"idempotencyKey":"dec:nominations|npc:3,npc:7|Nominate two houseguests."}}
<- {"t":"ack","ch":"chat","cid":"c7","d":{"accepted":true}}
<- {"t":"state","ch":"state","d":{"beatSeq":120,"reason":"decision"}}
```

The body is exactly the classic `orwellDecision` payload (section 4) plus `expectedBeatSeq` and `idempotencyKey`.
A stale beat is reconciled by the server and answered with a state edge `reason:"decision-reconciled"`, not an
error: the app re-reads `/status` and re-arms the card from the engine's current `pending`. Errors: `unknown-kind`,
`debounced` (`status`, `error`: the same decision just failed), `engine-error` (`status`), `no-game`,
`decision-failed`, `stale-beat` (reconcile failed). `POST /api/orwell/decision` stays the HTTP equivalent; `/play`
uses the socket, like the classic client.

### 3.6 State edges, layout, heartbeat, reconnect

* `{"t":"state"|"hud","ch":...,"d":{"beatSeq","reason","runId?"}}`: ids and beatSeq only, never a state body. On an
  edge the app re-reads its REST projections (section 2). `reason` values: `game-updated`, `run-started`,
  `message-added`, `decision`, `decision-reconciled`, `reconnect` (client-synthesised).
* `{"t":"layout","ch":"layout","d":{"windowId","state","deviceId","origin"}}` both ways; per device, last writer wins;
  apply only your own `deviceId`, drop your own `origin` echo (ADR 0017 two consistency models). Fire and forget.
* `{"t":"ping"}` from the server every few seconds: answer `{"t":"pong"}`. The app may send `ping`; the server
  answers `pong`.
* Reconnect: exponential backoff (0.5 s to 15 s); on reopen `hello` again, then `subscribe chat {fromSeq: highest+1}`
  and the edge channels, then one REST re-read. A network that cannot hold the socket cannot play: after the
  backoff budget the app shows the persistent "this network blocks the live connection" message (ADR 0017
  amendment), never a silent fallback.

## 4. Decision card payloads (unchanged from the classic `orwellDecision.js`)

`idempotencyKey` = `dec:<kind>|<option ids>|<prompt>` (stable per card, so a retry or double tap is a replay).

| `pending.kind` | options come from | body |
|---|---|---|
| `nominations` | `options[]`, pick 2 | `{kind, choice:[id,id]}` |
| `veto-decision` | `options[]` plus "Don't use" | `{kind, use:false}` or `{kind, use:true, save:id}` |
| `secret-veto` | fixed | `{kind, use:bool}` |
| `eviction-vote`, `final-eviction`, `tie-break`, `juror-vote`, `houseguests-choice`, `deal-offer` | `options[]` | `{kind, vote:id}` |
| `replacement` | `options[]` | `{kind, replacement:id}` |
| `comp-intent`, `comp-round` | fixed `compete`, `throw`, `play-safe` | `{kind, intent}` |
| `goodbye-message`, `exit-interview`, `finale-interview` | `options[]` (tones or stances) plus optional text | `{kind, vote:id, statement}` |
| `finale-statement`, `juror-question` | free text only | `{kind, statement}` |
| `finale-answer` | `appeals[]` | `{kind, appeal}` |
| `spectator-choice` | `options[]` | `{kind, vote:id}` |
| `self-evict` | confirm | `{kind, confirmed:true}` |
| `meeting-answer` (ORW-596) | open state answered in chat, never a card (classic `orwellDecision.js` line 42) | none from the card |
| `say-it-first` (ORW-743) | open state answered in chat, never a card | none from the card |
| `ceremony-step` (ORW-281; a watch step, NOT a decision: the engine refuses it) | Continue | `POST /api/orwell/ceremony-continue`, never a `decision` frame |

The server's sanctioned set is `DECISION_KINDS` in `frontend/src/orwell_engine.py` (imported by `ws_routes.py`); M1 adds a test that every kind in this table is
in it and that every kind in it has a row here or is named as classic-only. A kind not in the table shows its
prompt and options but cannot confirm (the same as the classic card); never a guessed payload.

## 5. Store model (one Zustand store, `frontend/web/src/store/gameStore.ts`)

| Slice | Contents | Only writer |
|---|---|---|
| `auth` | `unknown \| ok \| loggedOut` | bootstrap; the 401 handler |
| `boot`, `bootError`, `sessionId` | load state, the canonical id (from the `hello` ack once the socket is up) | bootstrap; the socket's ack handler |
| `conn` | `connecting \| live \| reconnecting \| blocked` | the socket module |
| `rows` | settled transcript (`text` public only) | bootstrap (history), send (optimistic row, adopt, fail), run commit, history reconcile |
| `run` | the live run: `{runId, clientMsgId, reply, reasoning, waiting, label, since}` | the chat-channel handler only, once per animation frame |
| `status`, `whereabouts`, `house`, `roster`, `pending`, `beatSeq` | the REST projections | the edge reader only |

Components read via selectors; no component fetches. The run handler never touches `status`; the edge reader never
touches `rows` or `run`. The transcript only appends; reconcile adds server rows by `id`/`seq` and never edits text
already shown.

## 6. Static serving and the dark switch

| Path | Response | Cache |
|---|---|---|
| `GET /play`, `GET /play/` | `ORWELL_PLAY_UI` off (default): `503` "not open on this server" page with a classic-UI link. On: `frontend/web/dist/index.html`, or a `503` "no build on this server" page with a classic-UI link if `dist/` is missing | `no-store` (503), `no-cache` (index) |
| `GET /play/assets/{hashed}` | off: `404`. On: the file from `dist/assets/`, gzip when accepted, containment-checked | `private, max-age=31536000, immutable` |

Defined in `frontend/routes/play_routes.py`; included from `frontend/app.py` after the orwell routes. Rollback:
remove the include. Why the switch: `deploy/orwell-update.sh` `build_play_app` (ORW-229, trust fix ORW-497) already
builds `frontend/web` on every box whose commit has `frontend/web/package.json` (unprivileged, non-fatal, in the
update's build phase before the commit point; the turn hold begins only after `swap_play_app`). Without the switch a
merge to main would put `/play` live on prod. Ryne's team turns it on per box when they say yes on ORW-1331.

## 7. Invariants (from `CLAUDE.md` "Front-end client conventions" and the ADRs)

* Reasoning never reaches the public bubble: two buffers from the first byte; the game build has no reasoning box
  (only behind the classic admin escape hatch `data-show-thinking`).
* The game build renders what the server delivered (ORW-1361): `/play` imports `frontend/static/js/markdown.js`
  (build alias `@classic`, `ui.js` stubbed) with `<body data-game-build>`; the browser redacts raw `npc:<id>` and
  folds an explicit `Thinking:` label at the server's boundary, and scrubs nothing else.
* Send outbox (F1): a send is written to `sessionStorage` (per tab, per user key) before the `turn` frame and
  released only when a server row with its `clientMsgId` is seen (a `user_message` event, a history row, or a
  `duplicate`+`finished` ack). A refused turn (`turn-failed`, an `event: error` that is terminal) takes the bubble
  back and restores the text to the composer; `update-holding` and a dropped socket keep it queued and re-send the
  same `clientMsgId`. An item drains only into its own session.
* Canonical binding: the app never selects, creates or deletes chat sessions except through the onboarding and
  new-season calls the classic screens make.
* Mirror (F5, ADR 0012): `/play` subscribes the same canonical session as any classic window, so a turn sent in one
  appears live in the other.

## 8. Gaps (use what exists; noted for the owning lane)

1. No "held" or "replaced" event yet (section 3.4): backend item B1 on ORW-1331, accepted by Ryne's team; `/play` is ready for it.
2. State edges carry no body: each edge costs two or three small REST reads. The delta design of the 2026-11-06
   version of this file (versioned `beatSeq` deltas, ring and snapshot resync) stays a proposal; not needed for v1.
3. `timeOfDay` and `dayNumber` are absent when the engine's time-of-day feature is off; the HUD shows week and phase.
4. The deploy builds `/play` but serves it only with `ORWELL_PLAY_UI=1` (section 6).

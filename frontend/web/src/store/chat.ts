// Chat orchestration over the game WebSocket: boot, send, resume, settle. The only module that sends turns.
// Contract: docs/design/fe-api-contract.md section 3 (ADR 0017 + its WebSocket-only amendment, ADR 0008, ADR 0012, ADR 0023).
//
//  - Boot reads the canonical session and its history over REST, then binds the socket (`hello`) and subscribes the
//    `chat` channel from seq 0: a run that is still going replays then tails (ADR 0017), and `running` brings the
//    waiting state back after a reload (ORW-1235: a held reply sends no delta to learn it from).
//  - A send is written to the outbox before the `turn` frame and released only when the server has its line
//    (`user_message`, a history row, or a `duplicate`+`finished` ack). Every re-send reuses the clientMsgId (ORW-941, ORW-1223).
//  - A run's frames are applied once by (runId, seq); a dropped socket resumes from the last applied seq + 1.
//  - When a run ends the transcript is reconciled by id and seq from `history?after_seq=` (ADR 0008).
import { fetchGameSession, fetchHistory } from '../api/game';
import { ApiError, setUnauthorizedHandler } from '../api/http';
import type { StreamEvent } from '../api/types';
import { StreamController } from '../stream/controller';
import { GameSocket, WsRequestError, type ChatAck, type HelloAck, type SocketListener, type SocketOptions } from '../ws/socket';
import { onEdge, startEdges } from './edges';
import { useStore } from './gameStore';
import { highestSeq, isSkippableUserPrompt, rowsFromHistory } from './merge';
import { loadOutbox, newClientMsgId, pendingFor, releaseSend, trackSend, type OutboxItem } from './outbox';
import type { ChatRow } from './types';

interface Tail {
  runId: string;
  applied: number;
  ctl: StreamController;
}

let sock: GameSocket | null = null;
let tail: Tail | null = null;
const doneRuns = new Set<string>();
/** Turns this tab sent whose run has not ended: clientMsgId -> runId (once acked). */
const ownTurns = new Map<string, string | null>();
/** A hidden cue that arrived while a reply was on its way: the latest one waits here and goes out when the house is quiet (ORW-1652). */
let pendingCue: string | null = null;
/** The highest seq of the last history read: the `after_seq` cursor. */
let serverCursor: number | null = null;
let flushing = false;
const retryTimers = new Map<string, ReturnType<typeof setTimeout>>();
let socketOptions: SocketOptions = {};

const MSG = {
  offline: 'Waiting for the connection. It goes out by itself when the connection is back.',
  holding: (s: number) => `The server is updating. Your line goes out by itself in about ${s} s.`,
  failed: "That didn't go through. Tap Retry: it is safe, the house never takes a line twice.",
  noReply: 'No reply came back for this line. Tap Retry to ask again (it is safe).',
  refused: 'The house would not take this line here. Reload the page and try again.',
};

function sink() {
  const s = useStore.getState();
  return {
    appendStream: s.appendStream,
    replaceStreamReply: s.replaceStreamReply,
    setWorking: s.setWorking,
    setStreamPhase: s.setStreamPhase,
    beat: s.beat,
    adoptUserMessage: (cmid: string, id: string | null, seq: number | null, content?: string) => {
      const st = useStore.getState();
      const mine = st.rows.some((r) => r.role === 'user' && r.clientMsgId === cmid);
      // ADR 0012 mirror: a line another window sent shows here as it is stored (production cues never do).
      if (!mine && content && content.trim() && !isSkippableUserPrompt(content) && !ownTurns.has(cmid) && !(id && st.rows.some((r) => r.id === id))) {
        st.addLocalRow({ key: id ?? cmid, id, seq, role: 'user', text: content.trim(), reasoning: '', clientMsgId: cmid, moment: null, state: 'sent' });
      } else st.adoptUserMessage(cmid, id, seq);
      releaseSend(cmid); // the server holds the line: the outbox copy is no longer needed (F1)
    },
    commitStream: s.commitStream,
    setPending: s.setPending,
    setNotice: s.setNotice,
  };
}

function serverCmids(rows: ChatRow[]): Set<string> {
  return new Set(rows.filter((r) => r.id && r.clientMsgId).map((r) => r.clientMsgId as string));
}

/** Read what the server added since the last read and merge it (ADR 0008: by id and seq, never doubled). */
async function reconcile(full = false): Promise<void> {
  const sid = useStore.getState().sessionId;
  if (!sid) return;
  try {
    const fresh = rowsFromHistory(await fetchHistory(sid, full ? null : serverCursor));
    const st = useStore.getState();
    if (full || serverCursor === null) st.reconcileRows(fresh);
    else st.reconcileDelta(fresh);
    const top = highestSeq(fresh);
    if (top !== null && (serverCursor === null || top > serverCursor)) serverCursor = top;
    pendingFor(sid, serverCmids(useStore.getState().rows));
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) return;
    // a failed read is retried by the next edge or settle
  }
}

// ── socket listener ───────────────────────────────────────────────────────────────────────────

const listener: SocketListener = {
  onConn(state) {
    useStore.getState().setConn(state);
    if (state !== 'live') tail?.ctl.abandon();
  },
  onHello(ack: HelloAck, reconnect: boolean) {
    const st = useStore.getState();
    if (ack.canonicalId && ack.canonicalId !== st.sessionId) {
      // Another window bound the game first (first-writer-wins): follow the canonical id (ADR 0012).
      st.setSession(ack.canonicalId);
      pendingCue = null; // a cue belongs to the session it was raised in
      serverCursor = null;
      void reconcile(true);
    }
    sock?.subscribeEdges();
    const from = tail && !doneRuns.has(tail.runId) ? tail.applied + 1 : 0;
    sock?.subscribeChat(from);
    flushCue();
    if (reconnect) {
      void reconcile();
      onEdge();
    }
  },
  onChatAck(ack: ChatAck) {
    const st = useStore.getState();
    if (!ack.hasRun || !ack.runId) {
      if (tail) {
        // The run we were tailing is gone (finished and evicted while we were away): settle from history.
        const t = tail;
        tail = null;
        doneRuns.add(t.runId);
        t.ctl.abandon();
        st.clearStream();
        void reconcile().then(() => settleOwnAfterReconcile());
      } else if (st.stream && !st.stream.runId && !hasUnackedOwn()) {
        st.clearStream();
      }
      void flushOutbox();
      return;
    }
    const runId = ack.runId;
    if (tail && tail.runId === runId) {
      void flushOutbox();
      return; // a resume of the run we already hold: frames continue from `fromSeq`
    }
    if (doneRuns.has(runId)) {
      void flushOutbox(); // a finished run we already rendered (a replayed edge, or a late subscribe)
      return;
    }
    if (ack.fromSeq > 0) {
      // We asked to resume a run that is not the one the server holds now: read this one from its start.
      sock?.subscribeChat(0);
      return;
    }
    tail?.ctl.abandon();
    tail = { runId, applied: ack.fromSeq - 1, ctl: new StreamController(sink()) };
    const own = ownCmidFor(runId);
    if (ack.running !== false || ack.headSeq >= 0) st.beginStream(runId, own);
    void flushOutbox();
  },
  onChatEvent(seq: number, d: Record<string, unknown>) {
    const t = tail;
    if (!t) return;
    if (seq <= t.applied) return; // a replayed frame already applied: never doubled
    t.applied = seq;
    const ev = d as StreamEvent;
    if (ev.done && typeof ev.runId === 'string' && ev.runId !== t.runId) return; // another run's late end (ORW-1379)
    t.ctl.handle(ev);
    if (t.ctl.outcome.sawDone) void settle(t);
  },
  onEdge(_ch, d) {
    onEdge();
    const reason = d.reason;
    const runId = typeof d.runId === 'string' ? d.runId : null;
    // A run another window started (ADR 0012 mirror): attach to it. An edge without a runId (the run was not yet
    // registered, or was evicted) attaches too; the subscribe's ack says which run, and a finished one is skipped.
    if (reason === 'run-started' && !tail && !(runId && doneRuns.has(runId))) sock?.subscribeChat(0);
    else if (reason === 'message-added' && !tail) void reconcile();
  },
  onRefused() {
    // The handshake was refused: usually a signed-out cookie. A REST read decides (a 401 flips to the sign-in screen).
    void fetchGameSession().catch(() => {});
  },
};

function hasUnackedOwn(): boolean {
  for (const r of ownTurns.values()) if (r === null) return true;
  return false;
}

function ownCmidFor(runId: string): string | null {
  for (const [cmid, r] of ownTurns) if (r === runId) return cmid;
  for (const [cmid, r] of ownTurns) if (r === null) return cmid;
  return null;
}

async function settle(t: Tail): Promise<void> {
  if (tail === t) tail = null;
  doneRuns.add(t.runId);
  const out = t.ctl.outcome;
  const st = useStore.getState();
  let cmid = out.clientMsgId;
  if (!cmid) for (const [c, r] of ownTurns) if (r === t.runId) cmid = c;
  if (out.paused || out.sawReply) st.setNotice(out.paused ? useStore.getState().notice : null);
  // Only this window's own line turns into a failed bubble with Retry; another window's run is that window's to retry.
  if (cmid && !ownTurns.has(cmid) && !loadOutbox().some((i) => i.clientMsgId === cmid)) cmid = null;
  if (cmid) {
    ownTurns.delete(cmid);
    if (out.failed) {
      st.setRowState(cmid, 'failed', out.error ? `${out.error} ${MSG.failed}` : MSG.failed);
    } else if (!out.sawReply && !out.paused) {
      st.setRowState(cmid, 'failed', MSG.noReply);
    } else {
      releaseSend(cmid);
    }
  }
  st.clearStream();
  await reconcile();
  onEdge();
  // A turn of ours still waits for its run (it queued behind this one): attach to whatever runs now.
  if (ownTurns.size && !tail) sock?.subscribeChat(0);
  flushCue();
}

/** After a run vanished while away: a line the server stored is settled by history; anything else is retried. */
function settleOwnAfterReconcile(): void {
  const have = serverCmids(useStore.getState().rows);
  for (const cmid of [...ownTurns.keys()]) {
    if (have.has(cmid)) {
      ownTurns.delete(cmid);
      releaseSend(cmid);
    }
  }
  void flushOutbox();
}

// ── sending ───────────────────────────────────────────────────────────────────────────────────

async function sendTurn(item: OutboxItem): Promise<void> {
  pendingCue = null; // the player spoke first: the narrator reads fresh state with their line, a cue is moot
  const st = useStore.getState();
  const cmid = item.clientMsgId;
  if (!sock || !sock.isLive) {
    st.setRowState(cmid, 'queued', MSG.offline);
    return;
  }
  ownTurns.set(cmid, ownTurns.get(cmid) ?? null);
  st.setRowState(cmid, 'sending');
  const beat = useStore.getState().status?.beatSeq;
  try {
    const d = await sock.request('turn', 'chat', {
      message: item.text,
      clientMsgId: cmid,
      expectedBeatSeq: typeof beat === 'number' ? beat : null,
      attachments: [],
      mode: 'agent',
    });
    if (d.duplicate && d.finished) {
      // The server already stored (and answered) this line: nothing runs again (ORW-1223).
      ownTurns.delete(cmid);
      releaseSend(cmid);
      const s = useStore.getState();
      if (s.stream && s.stream.clientMsgId === cmid && !s.stream.runId) s.clearStream();
      await reconcile();
      return;
    }
    const runId = typeof d.runId === 'string' ? d.runId : null;
    ownTurns.set(cmid, runId);
    const s = useStore.getState();
    if (!s.stream) s.beginStream(runId, cmid);
    if (runId && !tail && !doneRuns.has(runId)) sock.subscribeChat(0);
  } catch (e) {
    const code = e instanceof WsRequestError ? e.code : 'ws-send-failed';
    const s = useStore.getState();
    const placeholder = s.stream && s.stream.clientMsgId === cmid && !s.stream.runId;
    if (code === 'update-holding') {
      ownTurns.delete(cmid);
      if (placeholder) s.clearStream();
      const wait = Number((e as WsRequestError).detail.retryAfterMs) || 5000;
      s.setRowState(cmid, 'queued', MSG.holding(Math.ceil(wait / 1000)));
      scheduleRetry(cmid, wait);
    } else if (code === 'ws-not-open' || code === 'ws-send-failed' || code === 'ws-closed' || code === 'ws-ack-timeout') {
      // Not known to have started: it stays in the outbox and goes out with the same clientMsgId on reconnect.
      ownTurns.delete(cmid);
      if (placeholder) s.clearStream();
      s.setRowState(cmid, 'queued', MSG.offline);
    } else {
      ownTurns.delete(cmid);
      if (placeholder) s.clearStream();
      s.setRowState(cmid, 'failed', code === 'forbidden' || code === 'not-bound' ? MSG.refused : MSG.failed);
    }
  }
}

function scheduleRetry(cmid: string, ms: number): void {
  const old = retryTimers.get(cmid);
  if (old) clearTimeout(old);
  retryTimers.set(
    cmid,
    setTimeout(() => {
      retryTimers.delete(cmid);
      void retryMessage(cmid);
    }, ms),
  );
}

/** Re-send the outbox items the server does not have, oldest first, each with its own clientMsgId. */
async function flushOutbox(): Promise<void> {
  if (flushing || !sock?.isLive) return;
  const st = useStore.getState();
  const sid = st.sessionId;
  if (!sid) return;
  flushing = true;
  try {
    const todo = pendingFor(sid, serverCmids(st.rows));
    for (const item of todo) {
      if (ownTurns.has(item.clientMsgId) || retryTimers.has(item.clientMsgId)) continue;
      const row = useStore.getState().rows.find((r) => r.clientMsgId === item.clientMsgId && r.role === 'user');
      if (row && row.state === 'failed') continue; // the player decides: Retry
      if (!row) useStore.getState().addLocalRow(localRow(item, 'sending'));
      await sendTurn(item);
    }
  } finally {
    flushing = false;
  }
}

function localRow(item: OutboxItem, state: ChatRow['state']): ChatRow {
  return { key: item.clientMsgId, id: null, seq: null, role: 'user', text: item.text, reasoning: '', clientMsgId: item.clientMsgId, moment: null, state };
}

/** Send a player turn. Session-bound, idempotent on clientMsgId, reload-durable. Sends while a reply is pending are queued by the server in order (F3). */
export async function sendMessage(text: string): Promise<boolean> {
  const t = text.trim();
  const store = useStore.getState();
  const sid = store.sessionId;
  if (!t || !sid) return false;
  const item: OutboxItem = { clientMsgId: newClientMsgId(), sessionId: sid, text: t, ts: Date.now() };
  trackSend(item);
  store.addLocalRow(localRow(item, 'sending'));
  // The waiting state starts at the send (Kevin 12-01: every wait shows progress), not at the first server frame.
  if (!store.stream) store.beginStream(null, item.clientMsgId);
  await sendTurn(item);
  return true;
}

/** Retry a failed or queued line with its own clientMsgId (the server never runs a line twice). */
export async function retryMessage(clientMsgId: string): Promise<void> {
  const st = useStore.getState();
  const item = loadOutbox().find((i) => i.clientMsgId === clientMsgId);
  if (!item) {
    st.setRowState(clientMsgId, 'sent');
    return;
  }
  st.setNotice(null);
  if (!st.stream) st.beginStream(null, clientMsgId);
  await sendTurn(item);
}

/**
 * A hidden production cue (ORW-919): a turn with no player bubble, sent after a card is locked in or a ceremony step
 * moves, so the narrator voices the beat from fresh engine state. The server arms each cue and skips it in history
 * (`(Production cue` prefix). Texture only: held (one, the latest) while a reply is on its way or the socket is down, then sent
 * when that clears; dropped if the player speaks first or the session changes (ORW-1652: a card confirmed while the page's
 * replay of the last finished run was still showing used to lose its cue).
 */
export function sendHiddenCue(text: string): void {
  pendingCue = text; // one at a time, the latest wins
  flushCue();
}

/** Send the waiting cue once the socket is live and no reply is on its way (a stream ending, a socket binding, a turn settling). */
function flushCue(): void {
  const st = useStore.getState();
  if (pendingCue === null || !sock?.isLive || st.stream || ownTurns.size) return;
  const text = pendingCue;
  pendingCue = null;
  const cmid = newClientMsgId();
  ownTurns.set(cmid, null);
  st.beginStream(null, cmid);
  const beat = st.status?.beatSeq;
  void sock
    .request('turn', 'chat', { message: text, clientMsgId: cmid, expectedBeatSeq: typeof beat === 'number' ? beat : null, attachments: [], mode: 'agent' })
    .then((d) => {
      const runId = typeof d.runId === 'string' ? d.runId : null;
      ownTurns.set(cmid, runId);
      if (runId && !tail && !doneRuns.has(runId)) sock?.subscribeChat(0);
    })
    .catch(() => {
      ownTurns.delete(cmid);
      const s = useStore.getState();
      if (s.stream && s.stream.clientMsgId === cmid && !s.stream.runId) s.clearStream();
    });
}

export function stopActive(): void {
  const sid = useStore.getState().sessionId;
  if (sid) void fetch(`/api/chat/stop/${encodeURIComponent(sid)}`, { method: 'POST', credentials: 'same-origin' }).catch(() => {});
}

/** The decision up-frame (section 3.5): the classic body plus the CAS token and the idempotency key. */
/** ORW-1585: the card comes over plain web, so it can be up before the socket is. A Confirm pressed then waits this long for it instead of failing. */
export const DECISION_CONNECT_WAIT_MS = 5_000;

export async function sendDecision(body: Record<string, unknown>, idempotencyKey: string): Promise<Record<string, unknown>> {
  for (let waited = 0; (!sock || !sock.isLive) && waited < DECISION_CONNECT_WAIT_MS; waited += 100) await new Promise((r) => setTimeout(r, 100));
  if (!sock) throw new WsRequestError('ws-not-open');
  const beat = useStore.getState().status?.beatSeq;
  return sock.request('decision', 'chat', { ...body, expectedBeatSeq: typeof beat === 'number' ? beat : null, idempotencyKey });
}

// ── boot ──────────────────────────────────────────────────────────────────────────────────────

let booting: Promise<void> | null = null;
export function bootstrap(opts: SocketOptions = {}): Promise<void> {
  socketOptions = opts;
  // StrictMode (dev) mounts twice; one boot is enough and two would open two sockets.
  booting ??= doBootstrap();
  return booting;
}

async function doBootstrap(): Promise<void> {
  const st = useStore.getState();
  setUnauthorizedHandler(() => useStore.getState().setAuth('loggedOut'));
  try {
    const sid = await fetchGameSession();
    st.setAuth('ok');
    if (!sid) {
      st.setBoot('noGame');
      return;
    }
    st.setSession(sid);
    const rows = rowsFromHistory(await fetchHistory(sid));
    serverCursor = highestSeq(rows);
    st.setRows(rows);
    // Outbox lines the server never stored come back on screen at once, as queued, before the socket is up.
    for (const item of pendingFor(sid, serverCmids(rows))) st.addLocalRow(localRow(item, 'queued'));
    st.setBoot('ready');
    startEdges();
    sock = new GameSocket(listener, socketOptions);
    sock.connect(sid);
    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', () => {
        if (!document.hidden) sock?.kick();
      });
    }
    if (typeof window !== 'undefined') window.addEventListener('online', () => sock?.kick());
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) return; // the handler already flipped auth
    st.setBoot('error', e instanceof Error ? e.message : String(e));
  }
}

export const _test = {
  reset(): void {
    sock?.close();
    sock = null;
    tail = null;
    doneRuns.clear();
    ownTurns.clear();
    pendingCue = null;
    serverCursor = null;
    flushing = false;
    for (const t of retryTimers.values()) clearTimeout(t);
    retryTimers.clear();
    booting = null;
  },
  listener,
  get sock() {
    return sock;
  },
  setSocket(s: GameSocket | null) {
    sock = s;
  },
};

// A stream ending is the moment a held cue can go (the other triggers: the socket binding, a turn settling).
useStore.subscribe((s, p) => {
  if (p.stream && !s.stream) flushCue();
});

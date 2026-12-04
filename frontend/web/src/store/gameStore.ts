// The one game store. Slices and who writes them:
//   auth, boot, sessionId, rows, notice, draft  <- store/chat (boot, send, reconcile)
//   conn                                        <- store/chat, from the socket's state
//   stream                                      <- the chat-channel controller only (one write per animation frame)
//   status, whereabouts, game, roster, pending  <- the edge reader only (plus `orwell_pending` from the chat channel)
// Components read slices through selectors and never fetch on their own.
import { create } from 'zustand';
import type { GameState, GameStatus, Pending, RosterEntry, Whereabouts } from '../api/types';
import type { ConnState } from '../ws/socket';
import type { AuthState, BootState, ChatRow, LiveStream, PlayState, RowState } from './types';
import { mergeHistory, mergeDelta } from './merge';

export interface PlayActions {
  setAuth(a: AuthState): void;
  setBoot(b: BootState, error?: string | null): void;
  setSession(id: string | null): void;
  setConn(c: ConnState): void;
  setRows(rows: ChatRow[]): void;
  reconcileRows(server: ChatRow[]): void;
  /** Merge rows read with `after_seq` (newer than every server row held). */
  reconcileDelta(server: ChatRow[]): void;
  addLocalRow(row: ChatRow): void;
  adoptUserMessage(clientMsgId: string, id: string | null, seq: number | null): void;
  setRowState(clientMsgId: string, state: RowState, note?: string | null): void;
  beginStream(runId: string | null, clientMsgId: string | null, since?: number): void;
  appendStream(reply: string, reasoning: string): void;
  /** `realign_body` (hold off): the server's correction replaces the bubble's body. */
  replaceStreamReply(text: string): void;
  setWorking(label: string | null): void;
  setStreamPhase(phase: LiveStream['phase']): void;
  beat(): void;
  /** Turn the live stream into a stored assistant row (the stream text is kept, never taken back). */
  commitStream(saved: { id: string | null; moment: string | null }): void;
  clearStream(): void;
  setStatus(s: GameStatus | null): void;
  setWhereabouts(w: Whereabouts | null): void;
  setGame(g: GameState | null): void;
  setRoster(r: RosterEntry[]): void;
  setPending(p: Pending | null): void;
  setReadsHealthy(ok: boolean): void;
  removeRow(clientMsgId: string): void;
  setNotice(n: string | null): void;
  setDraft(text: string | null): void;
}

export const initialState: PlayState = {
  auth: 'unknown',
  boot: 'loading',
  bootError: null,
  sessionId: null,
  conn: 'idle',
  rows: [],
  stream: null,
  status: null,
  whereabouts: null,
  game: null,
  roster: [],
  pending: null,
  readsHealthy: true,
  notice: null,
  draft: null,
};

const now = () => Date.now();

export const useStore = create<PlayState & PlayActions>()((set, get) => ({
  ...initialState,
  setAuth: (auth) => set({ auth }),
  setBoot: (boot, error = null) => set({ boot, bootError: error }),
  setSession: (sessionId) => set({ sessionId }),
  setConn: (conn) => set({ conn }),
  setRows: (rows) => set({ rows }),
  reconcileRows: (server) => set((s) => ({ rows: mergeHistory(s.rows, server) })),
  reconcileDelta: (server) => set((s) => ({ rows: mergeDelta(s.rows, server) })),
  addLocalRow: (row) =>
    set((s) => (s.rows.some((r) => r.clientMsgId && r.clientMsgId === row.clientMsgId && r.role === row.role) ? s : { rows: [...s.rows, row] })),
  adoptUserMessage: (clientMsgId, id, seq) =>
    set((s) => ({
      rows: s.rows.map((r) =>
        r.clientMsgId === clientMsgId && r.role === 'user' ? { ...r, id: id ?? r.id, seq: seq ?? r.seq, key: id ?? r.key, state: 'sent' as const, note: null } : r,
      ),
    })),
  setRowState: (clientMsgId, state, note = null) =>
    set((s) => ({ rows: s.rows.map((r) => (r.clientMsgId === clientMsgId && r.role === 'user' ? { ...r, state, note } : r)) })),
  beginStream: (runId, clientMsgId, since) =>
    set((s) => {
      const cur = s.stream;
      // A stream already open for this turn (the waiting state began at the send) keeps its timer.
      if (cur && ((clientMsgId && cur.clientMsgId === clientMsgId) || (runId && cur.runId === runId) || (!cur.runId && !cur.reply))) {
        return { stream: { ...cur, runId: runId ?? cur.runId, clientMsgId: clientMsgId ?? cur.clientMsgId, lastBeat: now() } };
      }
      const t = since ?? now();
      return { stream: { runId, clientMsgId, reply: '', reasoning: '', working: null, since: t, lastBeat: t, phase: 'waiting' } };
    }),
  appendStream: (reply, reasoning) =>
    set((s) => {
      const t = now();
      const cur = s.stream ?? { runId: null, clientMsgId: null, reply: '', reasoning: '', working: null, since: t, lastBeat: t, phase: 'waiting' as const };
      return {
        stream: {
          ...cur,
          reply: cur.reply + reply,
          reasoning: cur.reasoning + reasoning,
          working: reply ? null : cur.working,
          lastBeat: t,
          phase: reply ? 'writing' : cur.phase,
        },
      };
    }),
  replaceStreamReply: (text) => set((s) => (s.stream && text.trim() ? { stream: { ...s.stream, reply: text, lastBeat: now() } } : s)),
  setWorking: (working) => set((s) => (s.stream ? { stream: { ...s.stream, working, lastBeat: now() } } : s)),
  setStreamPhase: (phase) => set((s) => (s.stream && s.stream.phase !== 'writing' ? { stream: { ...s.stream, phase, lastBeat: now() } } : s)),
  beat: () => set((s) => (s.stream ? { stream: { ...s.stream, lastBeat: now() } } : s)),
  commitStream: (saved) => {
    const st = get().stream;
    if (!st) return;
    const text = st.reply.trim();
    if (!text) {
      set({ stream: null });
      return;
    }
    const row: ChatRow = {
      key: saved.id ?? `live-${st.runId ?? now()}`,
      id: saved.id,
      seq: null,
      role: 'assistant',
      text,
      reasoning: st.reasoning,
      clientMsgId: null,
      moment: saved.moment,
      state: 'sent',
    };
    set((s) => ({ stream: null, rows: s.rows.some((r) => r.id && r.id === row.id) ? s.rows : [...s.rows, row] }));
  },
  clearStream: () => set({ stream: null }),
  setStatus: (status) => set({ status }),
  setWhereabouts: (whereabouts) => set({ whereabouts }),
  setGame: (game) => set({ game }),
  setRoster: (roster) => set({ roster }),
  setPending: (pending) => set({ pending }),
  setReadsHealthy: (readsHealthy) => set({ readsHealthy }),
  removeRow: (clientMsgId) => set((s) => ({ rows: s.rows.filter((r) => !(r.clientMsgId === clientMsgId && r.role === 'user')) })),
  setNotice: (notice) => set({ notice }),
  setDraft: (draft) => set({ draft }),
}));

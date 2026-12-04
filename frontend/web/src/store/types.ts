import type { GameState, GameStatus, Pending, RosterEntry, Whereabouts } from '../api/types';
import type { ConnState } from '../ws/socket';

/** `sending`: written, waiting for the server row. `queued`: the socket is down or an update holds turns; it goes out by itself.
 *  `failed`: the turn did not complete; the bubble offers Retry (same clientMsgId, so a retry can never double-send). */
export type RowState = 'sent' | 'sending' | 'queued' | 'failed';

export interface ChatRow {
  /** Stable React key: the server id once known, else the clientMsgId. */
  key: string;
  id: string | null;
  seq: number | null;
  role: 'user' | 'assistant';
  /** Public text only. Reasoning never lives here. */
  text: string;
  /** Reasoning channel, shown only in its own collapsible (off in the game build). */
  reasoning: string;
  clientMsgId: string | null;
  moment: string | null;
  state: RowState;
  /** Why a user row is queued or failed, in the player's words. */
  note?: string | null;
}

/** The live run: the reply being written (or held until checked, ADR 0023). */
export interface LiveStream {
  runId: string | null;
  clientMsgId: string | null;
  /** Public reply text (non-thinking deltas only), appended once per frame. */
  reply: string;
  reasoning: string;
  /** Quiet production-beat label while a tool runs. */
  working: string | null;
  /** ms epoch when the wait began (the send, or the attach to a running run). Drives the visible timer. */
  since: number;
  /** ms epoch of the last frame of this run (keepalives included): a long silence shows as a stall. */
  lastBeat: number;
  /** `checking`: held until checked (the default for game turns). `rewriting`: the server said a redo happened (B1 events, when present). */
  phase: 'waiting' | 'checking' | 'rewriting' | 'writing';
}

export type AuthState = 'unknown' | 'ok' | 'loggedOut';
export type BootState = 'loading' | 'ready' | 'noGame' | 'error';

export interface PlayState {
  auth: AuthState;
  boot: BootState;
  bootError: string | null;
  sessionId: string | null;
  conn: ConnState;
  rows: ChatRow[];
  stream: LiveStream | null;
  // game projections (written only by the edge reader, plus `orwell_pending` from the chat channel)
  status: GameStatus | null;
  whereabouts: Whereabouts | null;
  game: GameState | null;
  roster: RosterEntry[];
  pending: Pending | null;
  readsHealthy: boolean;
  /** A line from the house that is not a stored reply: the narrator pause line, an update hold. Shown above the composer. */
  notice: string | null;
  /** Text to put back in the composer (a refused send, or the cue after a decision). Consumed by the Composer. */
  draft: string | null;
}

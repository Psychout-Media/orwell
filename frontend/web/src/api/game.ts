import { getJson } from './http';
import type { GameState, GameStatus, HistoryRow, Pending, RosterEntry, Whereabouts } from './types';

export async function fetchGameSession(): Promise<string | null> {
  const r = await getJson<{ sessionId: string | null }>('/api/orwell/game-session');
  return r.sessionId ?? null;
}

/** The transcript. `afterSeq` reads only rows newer than the last one held (history_routes `page_history`). */
export async function fetchHistory(sessionId: string, afterSeq?: number | null): Promise<HistoryRow[]> {
  const q = typeof afterSeq === 'number' ? `?after_seq=${afterSeq}` : '';
  const r = await getJson<{ history: HistoryRow[] }>(`/api/history/${encodeURIComponent(sessionId)}${q}`);
  return r.history ?? [];
}

export function fetchStatus(signal?: AbortSignal): Promise<GameStatus> {
  return getJson<GameStatus>('/api/orwell/status', signal);
}

export async function fetchWhereabouts(signal?: AbortSignal): Promise<Whereabouts | null> {
  const r = await getJson<{ whereabouts?: Whereabouts | null; unavailable?: boolean }>('/api/orwell/whereabouts', signal);
  return r.unavailable ? null : (r.whereabouts ?? null);
}

export function fetchState(signal?: AbortSignal): Promise<GameState> {
  return getJson<GameState>('/api/orwell/state', signal);
}

export async function fetchRoster(): Promise<RosterEntry[]> {
  const r = await getJson<{ roster: RosterEntry[] }>('/api/orwell/roster');
  return r.roster ?? [];
}

export interface DecisionPayload {
  kind: string;
  choice?: string[];
  use?: boolean;
  save?: string;
  replacement?: string;
  vote?: string;
  statement?: string;
  appeal?: string;
  intent?: string;
  confirmed?: boolean;
}

/** Stable per-card key so a retried or double-tapped card is a verbatim replay on the server. */
export function decisionKey(p: Pending): string {
  return 'dec:' + p.kind + '|' + (p.options ?? []).map((o) => o.id).join(',') + '|' + (p.prompt ?? '');
}

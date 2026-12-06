// The ONE reader of the game projections (ORW-165's one-store rule). The socket's `state`/`hud` edges carry ids and
// beatSeq only (never a state body, Vault Wall), so on an edge this module re-reads the closed-shape REST projections:
//   /api/orwell/status      the HUD, the season bar and the decision card's `pending` (ORW-768)
//   /api/orwell/whereabouts the room strip (ORW-768)
//   /api/orwell/state       the cast wall, read only when beatSeq moved past the last read or on a cast change
//   /api/orwell/roster      only when the cast signature (`id:status` of `house`) changes
// Edges are coalesced: one read set in flight; an edge during a read queues exactly one more. A 60 s safety-net
// read runs while the tab is visible (the socket is the push path; the timer only covers a missed edge).
import { fetchRoster, fetchState, fetchStatus, fetchWhereabouts } from '../api/game';
import { setRoster as setRenderRoster } from '../markdown/render';
import { useStore } from './gameStore';

export const SAFETY_NET_MS = 60_000;
const DEBOUNCE_MS = 120;

let inFlight = false;
let again = false;
let started = false;
let timer: ReturnType<typeof setTimeout> | null = null;
let debounce: ReturnType<typeof setTimeout> | null = null;
let rosterSig = '';
let stateBeat: number | null = null;

function castSig(house: Array<{ id: string; status: string }> | undefined): string {
  return (house ?? []).map((h) => `${h.id}:${h.status}`).join(',');
}

export async function readAll(): Promise<void> {
  if (inFlight) {
    again = true;
    return;
  }
  inFlight = true;
  const store = useStore.getState();
  try {
    const [status, where] = await Promise.all([fetchStatus(), fetchWhereabouts().catch(() => null)]);
    store.setStatus(status);
    store.setPending(status.pending && status.pending.kind ? status.pending : null);
    store.setWhereabouts(where);
    const beat = typeof status.beatSeq === 'number' ? status.beatSeq : null;
    if (beat === null || beat !== stateBeat || !useStore.getState().game) {
      const g = await fetchState();
      stateBeat = beat;
      store.setGame(g);
      const sig = castSig(g.house);
      if (sig && sig !== rosterSig) {
        rosterSig = sig;
        const roster = await fetchRoster();
        store.setRoster(roster);
        setRenderRoster(roster.filter((r) => !r.isPlayer));
      }
    }
    store.setReadsHealthy(true);
  } catch {
    store.setReadsHealthy(false);
  } finally {
    inFlight = false;
    if (again) {
      again = false;
      void readAll();
    }
    arm();
  }
}

function arm(): void {
  if (!started) return;
  if (timer !== null) clearTimeout(timer);
  timer = null;
  if (typeof document !== 'undefined' && document.hidden) return;
  timer = setTimeout(() => void readAll(), SAFETY_NET_MS);
}

function onVisibility(): void {
  if (!document.hidden && started) void readAll();
}

export function startEdges(): void {
  if (started) return;
  started = true;
  document.addEventListener('visibilitychange', onVisibility);
  void readAll();
}

export function stopEdges(): void {
  started = false;
  if (timer !== null) clearTimeout(timer);
  if (debounce !== null) clearTimeout(debounce);
  timer = debounce = null;
  document.removeEventListener('visibilitychange', onVisibility);
}

/** A `state`/`hud` edge, a settled turn or a decision: coalesced re-read. */
export function onEdge(): void {
  if (!started) return;
  if (debounce !== null) clearTimeout(debounce);
  debounce = setTimeout(() => {
    debounce = null;
    void readAll();
  }, DEBOUNCE_MS);
}

export const _test = {
  reset(): void {
    inFlight = again = false;
    rosterSig = '';
    stateBeat = null;
  },
};

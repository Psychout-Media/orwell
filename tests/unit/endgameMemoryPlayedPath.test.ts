import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import type { SessionSnapshot } from "../../src/engine/sessionSnapshot";
import type { LiveSeasonState } from "../../src/engine/liveSeason";
import type { EdgeSignals } from "../../src/engine/relationshipConstants";
import type { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import type { EntityId } from "../../src/domain/ids";

/**
 * ORW-1631: ORWELL_ENDGAME_MEMORY must move a PLAYED game. The Final-3 eviction (finalHohMind) and the secret-veto replacement (npcReplacementPick)
 * are driven here through a real per-user session (`advanceGame` on a restored played Final 3 / secret-veto week), not a hand-built SeasonCtx.
 * Everything is symmetric between the two options, so the HOH's grudge in the memory ledger is the only thing that can break the tie. Roles only.
 */
type Edge = { from: EntityId; to: EntityId } & EdgeSignals;
const edge = (from: EntityId, to: EntityId, s: Partial<EdgeSignals> = {}): Edge =>
  ({ from, to, trust: 0.5, affinity: 0.5, threat: 0.4, alignment: 0, confidence: 0.5, reliability: 0.3, ...s });

type Live = LiveSeasonState & { ceremony?: { finalEvictee?: EntityId } };

async function setup(user: string, on: boolean, build: (npcs: EntityId[], out: EntityId[]) => { live: Live; edges: Edge[]; grudgeOn: EntityId; holder: EntityId }) {
  const reg = new GameSessionRegistry();
  await reg.resolver()("player", user).callTool("createCharacter", { playerName: "Player", seed: 31 });
  const snap = reg.snapshot(user) as SessionSnapshot;
  const ids = (snap as unknown as { house: { npcs: Array<{ id: EntityId }> } }).house.npcs.map((n) => n.id);
  const b = build(ids, [...ids.slice(5), "player"]);
  b.live.playedGame = true;
  b.live.npcMemory = { [b.holder]: { [b.grudgeOn]: [{ kind: "deal-broken", week: b.live.week, severity: 1 }] } };
  snap.live = b.live; snap.relationships = b.edges;
  reg.restore(user, snap);
  (reg.sandboxFor(user).session as GameSessionAdapter).setEndgameMemoryEnabled(on);
  await reg.resolver()("player", user).callTool("advanceGame", {});
  return reg.snapshot(user) as SessionSnapshot;
}

/** Final 3: two symmetric rivals; the HOH holds a grudge against the one the tie-break would otherwise keep (the later id). */
async function finalThree(user: string, on: boolean): Promise<{ evicted: EntityId; grudged: EntityId }> {
  let grudged = "" as EntityId;
  const after = await setup(user, on, (npcs, out) => {
    const [hoh, a, b] = [npcs[0]!, npcs[1]!, npcs[2]!];
    const [, second] = a.localeCompare(b) < 0 ? [a, b] : [b, a];
    grudged = second;
    const jurors = out.slice(out.length - 8);
    const edges: Edge[] = [edge(hoh, a), edge(hoh, b)];
    for (const j of jurors) edges.push(edge(hoh, j), edge(a, j), edge(b, j));
    const out2 = [...npcs.slice(3).map((n) => n), "player"];
    return { live: { week: 13, beat: "final-eviction", active: [hoh, a, b], hoh, vetoUsed: false, evictionOrder: out2, finished: false }, edges, grudgeOn: second, holder: hoh };
  });
  const l = after.live as Live;
  return { evicted: l.ceremony?.finalEvictee ?? l.evictionOrder[l.evictionOrder.length - 1]!, grudged };
}

/** Secret veto: the HOH names a replacement from symmetric options; the grudge is on the one the tie-break would otherwise pass over. */
async function secretVeto(user: string, on: boolean): Promise<{ replacement: EntityId; grudged: EntityId }> {
  let grudged = "" as EntityId;
  const after = await setup(user, on, (npcs, out) => {
    const [hoh, n1, n2, o1, o2] = [npcs[0]!, npcs[1]!, npcs[2]!, npcs[3]!, npcs[4]!];
    const [, second] = o1.localeCompare(o2) < 0 ? [o1, o2] : [o2, o1];
    const edges: Edge[] = [o1, o2, n1, n2].map((t) => edge(hoh, t));
    const live: Live = { week: 13, beat: "eviction", active: [hoh, n1, n2, o1, o2], hoh, vetoUsed: false, finalNominees: [n1, n2], secretVeto: { holder: n1, used: false }, preEvictionNightPassed: true, evictionOrder: out, finished: false };
    grudged = second;
    return { live, edges, grudgeOn: second, holder: hoh };
  });
  const l = after.live as Live;
  return { replacement: l.finalNominees![1]!, grudged };
}

describe("ORWELL_ENDGAME_MEMORY on a played game (real session path)", () => {
  it("the NPC final HOH's Final-3 eviction follows what they remember, and only with the switch on", async () => {
    const on = await finalThree("orw1631-f3-on", true);
    const off = await finalThree("orw1631-f3-off", false);
    expect(on.evicted).toBe(on.grudged);
    expect(off.evicted).not.toBe(off.grudged);
  });
  it("the secret-veto replacement follows what the HOH remembers, and only with the switch on", async () => {
    const on = await secretVeto("orw1631-sv-on", true);
    const off = await secretVeto("orw1631-sv-off", false);
    expect(on.replacement).toBe(on.grudged);
    expect(off.replacement).not.toBe(off.grudged);
  });
});

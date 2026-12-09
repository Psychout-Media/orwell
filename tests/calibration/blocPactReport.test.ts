import { describe, it } from "vitest";
import { newLiveGame, advanceUntil, cloneSnapshot, resumeFrom, type LiveGame } from "../../features/support/liveEvictionNight";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { detectBlocs } from "../../src/engine/blocs";
import type { BlocPact, PactLedgerJSON } from "../../src/engine/blocPacts";
import type { SessionSnapshot } from "../../src/engine/sessionSnapshot";
import type { EntityId } from "../../src/domain/ids";

/**
 * REPORT, NOT A GATE (0212 / ORW-1340, spec slice 1's sizing run; the spec's gates 1-3 are a RUNNER measurement). A matched-snapshot balance check: real seeded seasons through the live adapter, three
 * cast members close friends from day one (as the 0043 scenario), each eviction parked just before the count and played twice from the SAME snapshot as a played game: the pact flag ON against OFF.
 * Prints, over every parked vote: the pacts agreed, members, kept and broken verdicts, breaks the count showed, ballots the pact moved, evictions that changed, and the trio's ballot agreement both ways.
 *
 * Skipped unless ORWELL_BLOC_PACT_REPORT=1. ORWELL_BLOC_PACT_REPORT_SEEDS (default 40), ORWELL_BLOC_PACT_REPORT_WEEKS (default 7).
 */
const RUN = process.env.ORWELL_BLOC_PACT_REPORT === "1";
const N = Number.parseInt(process.env.ORWELL_BLOC_PACT_REPORT_SEEDS ?? "40", 10);
const WEEKS = Number.parseInt(process.env.ORWELL_BLOC_PACT_REPORT_WEEKS ?? "7", 10);
const TRIO: EntityId[] = ["npc:1", "npc:2", "npc:3"];
type LiveX = { week: number; beat?: string; finalNominees?: EntityId[]; eviction?: unknown; active: EntityId[]; blocPacts?: PactLedgerJSON; voteRecord?: Array<{ week: number; evictee: EntityId; voteOf: Record<string, EntityId> }> };
type S = { rel: { edge(a: string, b: string): { trust: number; affinity: number; threat: number } }; setBlocPactEnabled(on: boolean): void };
const liveOf = (g: LiveGame): LiveX => g.session.snapshot().live as unknown as LiveX;

function play(snap: SessionSnapshot, seed: number, week: number, on: boolean): { rec?: { evictee: EntityId; voteOf: Record<string, EntityId> }; pacts: BlocPact[] } {
  const g = resumeFrom(snap, seed, on ? "bp-on" : "bp-off");
  g.session.noteMessage({ messageId: `m-${seed}-${week}` });
  (g.session as unknown as S).setBlocPactEnabled(on);
  advanceUntil(g, () => !!liveOf(g).voteRecord?.some((r) => r.week === week), 200);
  const l = liveOf(g);
  return { rec: l.voteRecord?.find((r) => r.week === week), pacts: (l.blocPacts?.items ?? []).filter((p) => p.week === week) };
}
const trioAgree = (voteOf: Record<string, EntityId>): [number, number] => {
  const b = TRIO.map((m) => voteOf[m]).filter((x): x is EntityId => x !== undefined);
  let a = 0, n = 0;
  for (let i = 0; i < b.length; i++) for (let j = i + 1; j < b.length; j++) { n++; if (b[i] === b[j]) a++; }
  return [a, n];
};

describe.skipIf(!RUN)("0212 bloc pact balance report (matched snapshots, pact on vs off)", () => {
  it("prints the vote-outcome difference", () => {
    GameSessionAdapter.setTimeOfDayEnabled(false);
    const t = { votes: 0, withBloc: 0, pacts: 0, members: 0, kept: 0, broken: 0, visible: 0, moved: 0, evictChanged: 0, onA: 0, onN: 0, offA: 0, offN: 0, ballots: 0, targetOut: 0, meUp: 0, meOutOn: 0, meOutOff: 0 };
    try {
      for (let seed = 1; seed <= N; seed++) {
        const g = newLiveGame(seed, "bp");
        for (const a of TRIO) for (const b of TRIO) if (a !== b) { const e = (g.session as unknown as S).rel.edge(a, b); e.trust = 0.95; e.affinity = 0.95; e.threat = 0; }
        for (let wk = 0; wk < WEEKS; wk++) {
          if (!advanceUntil(g, () => { const l = liveOf(g); return l.beat === "eviction" && !!l.finalNominees && !l.eviction; })) break;
          const l = liveOf(g);
          const c = g.session.ctx();
          const blocs = detectBlocs({ rel: (g.session as unknown as S).rel as Parameters<typeof detectBlocs>[0]["rel"], active: l.active, ...(c.loyaltyOf ? { loyaltyOf: c.loyaltyOf } : {}), ...(c.allianceTie ? { tieBoost: c.allianceTie } : {}) });
          const snap = cloneSnapshot(g);
          const on = play(snap, seed, l.week, true), off = play(snap, seed, l.week, false);
          if (on.rec && off.rec) {
            t.votes++; if (blocs.length) t.withBloc++;
            t.pacts += on.pacts.length;
            for (const p of on.pacts) {
              t.members += p.members.length;
              for (const v of Object.values(p.verdicts)) { if (v === "kept") t.kept++; else t.broken++; }
              const forT = Object.values(on.rec.voteOf).filter((x) => x === p.target).length, forO = Object.values(on.rec.voteOf).filter((x) => x === p.other).length;
              const voted = p.members.filter((m) => on.rec!.voteOf[m] !== undefined);
              const broke = voted.some((m) => on.rec!.voteOf[m] !== p.target);
              if (broke && (forT < voted.length || forT < forO)) t.visible++;
              if (on.rec.evictee === p.target) t.targetOut++;
            }
            const ballots = Object.keys(on.rec.voteOf);
            t.ballots += ballots.length;
            t.moved += ballots.filter((k) => on.rec!.voteOf[k] !== off.rec!.voteOf[k]).length;
            if (on.rec.evictee !== off.rec.evictee) t.evictChanged++;
            if ((l.finalNominees as string[]).includes("player")) { t.meUp++; if (on.rec.evictee === "player") t.meOutOn++; if (off.rec.evictee === "player") t.meOutOff++; }
            const [a1, n1] = trioAgree(on.rec.voteOf), [a0, n0] = trioAgree(off.rec.voteOf);
            t.onA += a1; t.onN += n1; t.offA += a0; t.offN += n0;
          }
          if (!advanceUntil(g, (v) => v.event?.beat === "eviction-result")) break;
        }
      }
    } finally { GameSessionAdapter.setTimeOfDayEnabled(null); }
    const pct = (a: number, b: number): string => (b ? ((100 * a) / b).toFixed(1) : "n/a");
    console.log(`[0212 report] seeds=${N} weeks<=${WEEKS} votes=${t.votes} (with a detected bloc: ${t.withBloc})`);
    console.log(`[0212 report] pacts=${t.pacts} members=${t.members} verdicts kept=${t.kept} broken=${t.broken} breaks the count showed=${t.visible} pact target evicted=${t.targetOut}/${t.pacts}`);
    console.log(`[0212 report] ballots moved by the pact=${t.moved}/${t.ballots} (${pct(t.moved, t.ballots)}%), evictions changed=${t.evictChanged}/${t.votes} (${pct(t.evictChanged, t.votes)}%)`);
    console.log(`[0212 report] player on the block=${t.meUp}, evicted: pact on ${t.meOutOn} vs off ${t.meOutOff} (the finals-reach read: the pact acts only in played games)`);
    console.log(`[0212 report] trio ballot agreement: pact on ${pct(t.onA, t.onN)}% (${t.onA}/${t.onN}) vs off ${pct(t.offA, t.offN)}% (${t.offA}/${t.offN})`);
  }, 3_600_000);
});

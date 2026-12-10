import { describe, it } from "vitest";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import { GameSessionRegistry } from "../../src/composition/registry";
import { detectBlocs, blocFor } from "../../src/engine/blocs";
import { npc } from "../../src/domain/ids";
import type { EntityId } from "../../src/domain/ids";
import { resolvePending } from "../../features/support/answerPending";

/**
 * REPORT, NOT A GATE (0212 / ORW-1340, spec gate 1). The 0043 scenario's own logic (the same `blPlayOne` as features/step_definitions/emergent_blocs.steps.ts: the trio with bloc bonds seeded vs unseeded, 10 weeks)
 * over a seed slice [FROM, TO) so 200 seeds run as four slices of 50. Prints, per slice, the raw counts; sum the slices for the lift. The pact flag follows ORWELL_BLOC_PACT (unset = ON, `0` = the control).
 * Skipped unless ORWELL_BLOC_LIFT_REPORT=1. ORWELL_BLOC_LIFT_FROM (default 1), ORWELL_BLOC_LIFT_TO (default 51, exclusive).
 */
const RUN = process.env.ORWELL_BLOC_LIFT_REPORT === "1";
const FROM = Number.parseInt(process.env.ORWELL_BLOC_LIFT_FROM ?? "1", 10);
const TO = Number.parseInt(process.env.ORWELL_BLOC_LIFT_TO ?? "51", 10);
const BL_LIFT_WEEKS = 10;
const members: EntityId[] = [npc(1), npc(2), npc(3)];
interface BlocCoordination { agreePairs: number; votePairs: number; mateNoms: number; trioHohWeeks: number; mateNomViolations: string[] }

function blPlayOne(seedBonds: boolean, user: string, members: EntityId[], seed: number): BlocCoordination {
  const reg = new GameSessionRegistry();
  const sb = reg.sandboxFor(user);
  sb.session.createCharacter({ playerName: "The Player", seed });
  if (seedBonds) {
    // Seed the trio's iron mutual bonds ONCE; from here the engine's live folds own the graph.
    for (const a of members) for (const b of members) if (a !== b) {
      const e = sb.engine.relationships.edge(a, b);
      e.trust = 0.95; e.affinity = 0.95; e.threat = 0;
    }
  }
  const s = sb.session;
  const nomsByWeek = new Map<number, { hoh: EntityId; noms: EntityId[]; hohBloc: readonly EntityId[] }>();
  for (let i = 0; i < 1500; i++) {
    const v = s.advanceGame();
    if (v.pending) {
      resolvePending(v.pending, (req) => s.submitDecision(req));
    }
    const st = s.gameStatus();
    if (st.hoh && st.nominees.length === 2 && !nomsByWeek.has(st.week)) {
      // The HOH's bloc AS IT STANDS at the nominations: blocs are read from the live edges, so a bond the season has broken is no bloc any more (ADR 0002).
      const hohBloc = blocFor(detectBlocs({ rel: sb.engine.relationships, active: s.snapshot().live!.active }), st.hoh.id)?.members ?? [];
      nomsByWeek.set(st.week, { hoh: st.hoh.id, noms: st.nominees.map((n) => n.id), hohBloc });
    }
    if (v.status.week > BL_LIFT_WEEKS || v.finished) break;
  }
  // Trio nomination shielding, read from the public ceremony record.
  let mateNoms = 0;
  let trioHohWeeks = 0;
  const mateNomViolations: string[] = [];
  for (const [week, { hoh, noms, hohBloc }] of nomsByWeek) {
    if (!members.includes(hoh)) continue;
    trioHohWeeks++;
    for (const nom of noms) {
      if (members.includes(nom)) {
        mateNoms++;
        if (hohBloc.includes(nom)) mateNomViolations.push(`bloc HOH nominated a bloc-mate in week ${week}`);
      }
    }
  }
  // Trio ballot agreement, read from the ENGINE's own per-week ballot record.
  const record = s.snapshot().live?.voteRecord ?? [];
  let agreePairs = 0;
  let votePairs = 0;
  for (const wk of record) {
    const ballots = members.map((m) => wk.voteOf[m]).filter((b): b is EntityId => b !== undefined);
    for (let i = 0; i < ballots.length; i++) {
      for (let j = i + 1; j < ballots.length; j++) {
        votePairs++;
        if (ballots[i] === ballots[j]) agreePairs++;
      }
    }
  }
  return { agreePairs, votePairs, mateNoms, trioHohWeeks, mateNomViolations };
}

describe.skipIf(!RUN)("0212 bloc lift report (0043 scenario logic, seeded trio vs unseeded)", () => {
  it("prints the slice counts", { timeout: 3_600_000 }, () => {
    GameSessionAdapter.setTimeOfDayEnabled(false); // the played-game profile of the 0043 scenario (as blocPactReport)
    const sum = (seedBonds: boolean): BlocCoordination => {
      const acc: BlocCoordination = { agreePairs: 0, votePairs: 0, mateNoms: 0, trioHohWeeks: 0, mateNomViolations: [] };
      for (let seed = FROM; seed < TO; seed++) {
        const r = blPlayOne(seedBonds, `${seedBonds ? "bl-cond" : "bl-base"}-${seed}`, members, seed);
        acc.agreePairs += r.agreePairs; acc.votePairs += r.votePairs; acc.mateNoms += r.mateNoms; acc.trioHohWeeks += r.trioHohWeeks; acc.mateNomViolations.push(...r.mateNomViolations);
      }
      return acc;
    };
    const base = sum(false), cond = sum(true);
    GameSessionAdapter.setTimeOfDayEnabled(null);
    console.log(`[0212 lift] pact=${process.env.ORWELL_BLOC_PACT ?? "default"} seeds=[${FROM},${TO}) ` + JSON.stringify({ base: { ...base, mateNomViolations: base.mateNomViolations.length }, cond: { ...cond, mateNomViolations: cond.mateNomViolations.length } }));
  });
});

import { describe, it } from "vitest";
import { playSeason } from "../support/whatFired/player";
import type { BlocPact, PactLedgerJSON } from "../../src/engine/blocPacts";
import type { EntityId } from "../../src/domain/ids";

/**
 * REPORT, NOT A GATE (0212 / ORW-1340, gate 1 on a path where pacts form). Real PLAYED seasons (`playSeason`, the scripted talking player: it announces messages, so `live.playedGame` is true) with the trio's bloc bonds seeded,
 * each seed played twice from the same seed AND the same sandbox user (the user keys the off-screen and relationship draws, so the two arms differ only by the flag; playSeason builds a fresh runtime per call), the pact flag ON against OFF (the session's own setter, the switch ORWELL_BLOC_PACT=0 sets). Prints per arm: pacts formed, verdicts kept and broken (per season), the trio's
 * ballot agreement, and whether the player reached the Final 2 / won. One line per arm, sums over the slice.
 * Skipped unless ORWELL_BLOC_PLAYED_REPORT=1. ORWELL_BLOC_PLAYED_FROM (default 1) / ORWELL_BLOC_PLAYED_TO (default 7, exclusive).
 */
const RUN = process.env.ORWELL_BLOC_PLAYED_REPORT === "1";
const FROM = Number.parseInt(process.env.ORWELL_BLOC_PLAYED_FROM ?? "1", 10);
const TO = Number.parseInt(process.env.ORWELL_BLOC_PLAYED_TO ?? "7", 10);
const TRIO: EntityId[] = ["npc:1", "npc:2", "npc:3"];
type L = { blocPacts?: PactLedgerJSON; voteRecord?: Array<{ voteOf: Record<string, EntityId> }>; finalTwo?: string[]; winner?: string; finished?: boolean; played?: boolean; playedGame?: boolean };

describe.skipIf(!RUN)("0212 bloc pact played-season report (pact on vs off, same seeds)", () => {
  it("prints per-arm sums", { timeout: 3_600_000 }, async () => {
    for (const on of [true, false]) {
      const t = { seasons: 0, played: 0, pacts: 0, members: 0, kept: 0, broken: 0, malformedRows: 0, agree: 0, pairs: 0, f2: 0, wins: 0, finished: 0 };
      for (let seed = FROM; seed < TO; seed++) {
        await playSeason({
          seed, user: `bpp-${seed}`, survive: true,
          setup: (s) => {
            s.setBlocPactEnabled(on);
            for (const a of TRIO) for (const b of TRIO) if (a !== b) { const e = s.rel.edge(a, b); e.trust = 0.95; e.affinity = 0.95; e.threat = 0; }
          },
          after: ({ sess }) => {
            const l = sess.snapshot().live as L;
            t.seasons++; if (l.playedGame === true) t.played++; if (l.finished) t.finished++;
            for (const p of ((l.blocPacts?.items ?? []) as BlocPact[])) {
              t.pacts++; t.members += p.members.length;
              for (const v of Object.values(p.verdicts)) { if (v === "kept") t.kept++; else t.broken++; }
              // a malformed row: the verdict keys are not exactly the members, or a value is neither kept nor broken
              const keys = Object.keys(p.verdicts).sort(), ms = [...p.members].sort();
              if (keys.length !== ms.length || keys.some((k, i) => k !== ms[i]) || Object.values(p.verdicts).some((v) => v !== "kept" && v !== "broken")) t.malformedRows++;
            }
            for (const r of l.voteRecord ?? []) {
              const b = TRIO.map((m) => r.voteOf[m]).filter((x): x is EntityId => x !== undefined);
              for (let i = 0; i < b.length; i++) for (let j = i + 1; j < b.length; j++) { t.pairs++; if (b[i] === b[j]) t.agree++; }
            }
            if (l.finalTwo?.includes("player")) t.f2++;
            if (l.winner === "player") t.wins++;
          },
        });
      }
      console.log(`[0212 played] pact=${on ? "on" : "off"} seeds=[${FROM},${TO}) ${JSON.stringify(t)}`);
    }
  });
});

import { describe, it } from "vitest";
import { playSeason } from "../support/whatFired/player";
import { passiveAnswer, solidAnswer, recklessAnswer, type Arm } from "./calibrationArms";

/**
 * REPORT, NOT A GATE (ORW-1596, child of ORW-1340). The three PO play styles (passive / solid / reckless: their decisions are the ones `calibrationArms.ts` makes) played through the PLAYED driver
 * (`playSeason`: the scripted talking player announces messages, so `live.playedGame` is true and the 0212 bloc pact forms), with the bloc pact ON against OFF, each seed played from the same sandbox user
 * for both pact settings (the user keys the off-screen and relationship draws, so the two settings differ only by the flag). The autoplay arms are pact-blind (no played game); this is the measure of the
* player's Final 2 reach and wins with pacts, per style. Prints one line per style and pact setting: `[1596 played] survive=0|1 arm=<style> pact=on|off seeds=[F,T) {json}`.
 * ORW-1596: ORWELL_PO_PLAYED_SOCIAL=solid plays every style with the solid social player (`survive` + `solid`: steady bonding, one lasting alliance, no hostile moves unless
 * provoked, deals only when on the block); unset keeps the plain talking rotation (hostile from week 1), as before.
 * Skipped unless ORWELL_PO_PLAYED_REPORT=1. ORWELL_PO_PLAYED_FROM (default 1) / ORWELL_PO_PLAYED_TO (default 4, exclusive) / ORWELL_PO_PLAYED_ARMS (default passive,solid,reckless) / ORWELL_PO_PLAYED_SURVIVE=1 (the played driver's survival script: the plain scripted player is voted out before the Final 2 in every season measured, 0 of 1200).
 */
const RUN = process.env.ORWELL_PO_PLAYED_REPORT === "1";
const FROM = Number.parseInt(process.env.ORWELL_PO_PLAYED_FROM ?? "1", 10);
const SURVIVE = process.env.ORWELL_PO_PLAYED_SURVIVE === "1";
const TO = Number.parseInt(process.env.ORWELL_PO_PLAYED_TO ?? "4", 10);
const SOCIAL = process.env.ORWELL_PO_PLAYED_SOCIAL;
if (SOCIAL !== undefined && SOCIAL !== "solid") throw new Error(`ORWELL_PO_PLAYED_SOCIAL: unknown social script "${SOCIAL}" (use solid, or leave it unset)`);
type Style = Exclude<Arm, "managed">;
const STYLES: readonly Style[] = ["passive", "solid", "reckless"];
// a typo must not run another style's decisions under the wrong label: unknown names stop the run before any season is played
const ARMS: Style[] = (process.env.ORWELL_PO_PLAYED_ARMS ?? STYLES.join(",")).split(",").map((a) => a.trim()).map((a) => {
  if (!(STYLES as readonly string[]).includes(a)) throw new Error(`ORWELL_PO_PLAYED_ARMS: unknown style "${a}" (use ${STYLES.join(", ")})`);
  return a as Style;
});
type L = { finalTwo?: string[]; winner?: string; finished?: boolean; playedGame?: boolean; blocPacts?: { items?: unknown[] } };
type Pending = { kind: string; options: Array<{ id: string; name: string }>; appeals?: string[]; juror?: { id: string; name: string }; finalist?: { id: string; name: string }; evictee?: { id: string; name: string } };

describe.skipIf(!RUN)("ORW-1596 PO play styles through the played driver (pact on vs off, same seeds)", () => {
  for (const arm of ARMS) {
    it(`${arm}: prints per-setting sums`, { timeout: 14_400_000 }, async () => {
      for (const on of [true, false]) {
        const t = { seasons: 0, played: 0, finished: 0, pacts: 0, f2: 0, wins: 0 };
        for (let seed = FROM; seed < TO; seed++) {
          let allies: Set<string> | undefined;
          const rk = { friend: undefined as string | undefined };
          await playSeason({
            seed, user: `po-${seed}`,
            ...(SOCIAL === "solid" ? { survive: true, solid: true } : SURVIVE ? { survive: true } : {}),
            setup: (s) => { s.setBlocPactEnabled(on); },
            decide: (p: Pending, sess) => {
              const gs = sess.getGameState() as { week?: number; house?: Array<{ id: string; status: string }> };
              const live = (gs.house ?? []).filter((h) => h.status === "active" && h.id !== "player").map((h) => h.id);
              if (arm === "passive") return passiveAnswer(p);
              if (arm === "solid") { allies ??= new Set(live.slice(0, 2)); return solidAnswer(p, allies); }
              if (live.length > 1) rk.friend = live[((gs.week ?? 0) + 1) % live.length];
              return recklessAnswer(p, rk);
            },
            after: ({ sess }) => {
              const l = sess.snapshot().live as L;
              t.seasons++; if (l.playedGame === true) t.played++; if (l.finished) t.finished++;
              t.pacts += l.blocPacts?.items?.length ?? 0;
              if (l.finalTwo?.includes("player")) t.f2++;
              if (l.winner === "player") t.wins++;
            },
          });
        }
        console.log(`[1596 played] survive=${SURVIVE ? 1 : 0} arm=${arm} pact=${on ? "on" : "off"}${SOCIAL ? ` social=${SOCIAL}` : ""} seeds=[${FROM},${TO}) ${JSON.stringify(t)}`);
      }
    });
  }
});

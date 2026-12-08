import { playMixGame } from "./houseMixDriver";

/** ORW-1425: the real-play game of tests/unit/orw723AssurancePull.test.ts, moved here so the test can run each seed in its own process (a seed is ~40 s of one core; eight in a row made this file the longest of the unit suite). */
type Live = { assurances?: { items: Array<{ id: string; from: string; to: string; kind: string; status: string; source: string }> }; beliefs?: Record<string, Array<{ kind: string; subject: string; value: boolean }>> };
type Sess = { assuranceBindFor(v: string, fn: readonly [string, string]): string | undefined; live?: Live & { hoh?: string; finalNominees?: [string, string] }; assurancePullOf(v: string, n: string): number; assuranceVoteFor(n: string, v: string): number; setAssurancePullEnabled(on: boolean): void };

export async function play(seed: number, off: boolean) {
  const kept: number[] = [], broke: number[] = [], shields = new Set<number>();
  const decided = new Map<string, { pull: number; shield: number }>();
  let brokenSeen = 0, claimOnceOk = true, illegal = 0, bindsSeen = 0;
  const bound = new Set<string>(), finalStatus = new Map<string, string>();
  const was = process.env.ORWELL_ASSURANCE_PULL;
  if (off) process.env.ORWELL_ASSURANCE_PULL = "0"; else delete process.env.ORWELL_ASSURANCE_PULL;
  try {
    await playMixGame(seed, 2500, { advanceEvery: 6, stopAtWeek: 5, onStep: (s) => {
      const sess = s as Sess;
      const fnn = sess.live?.finalNominees;
      for (const a of sess.live?.assurances?.items ?? []) {
        finalStatus.set(a.id, a.status);
        if (a.status === "open" && fnn && fnn.length === 2) {
          const sp = sess.assuranceBindFor(a.from, fnn);
          if (sp === a.to) { bound.add(a.id); bindsSeen++; if (a.from === sess.live?.hoh || fnn.includes(a.from) || a.from === "player" || sess.assuranceVoteFor(a.to, a.from) === 0) illegal++; } else bound.delete(a.id); // ORW-1159: the pull moves with the bond and threat in the days before the vote; a bind the engine itself withdrew (the verdict turned to break) is no longer a bound voter at the ballot
        }
      }
      for (const a of sess.live?.assurances?.items ?? []) {
        if (a.source !== "npc" || a.from === "player" || a.to === "player" || a.kind !== "vote") continue;
        if (a.status === "open") { const sh = sess.assuranceVoteFor(a.to, a.from); shields.add(Math.round(sh * 1000)); decided.set(a.id, { pull: sess.assurancePullOf(a.from, a.to), shield: sh }); }
        else if (a.status === "broken" && decided.has(a.id) && !decided.has(`seen:${a.id}`)) {
          decided.set(`seen:${a.id}`, { pull: 0, shield: 0 }); brokenSeen++;
          const claims = (sess.live?.beliefs?.[a.to] ?? []).filter((c) => c.kind === "lied-to-me" && c.subject === a.from && c.value);
          if (claims.length > 1) claimOnceOk = false;
        }
      }
    } });
    for (const [id, d] of decided) if (!id.startsWith("seen:")) (d.shield > 0 ? kept : broke).push(d.pull);
  } finally { if (was === undefined) delete process.env.ORWELL_ASSURANCE_PULL; else process.env.ORWELL_ASSURANCE_PULL = was; }
  const boundBroken = [...bound].filter((id) => finalStatus.get(id) === "broken").length;
  return { kept, broke, shields, brokenSeen, claimOnceOk, illegal, bindsSeen, boundBroken };
}

// Child-process entry: `node --import tsx tests/support/orw723Play.ts <seed> <off:0|1>` prints the result as one JSON line (the shields Set as an array).
if (process.argv[1] && /orw723Play\.ts$/.test(process.argv[1])) {
  const [seed, off] = [Number(process.argv[2]), process.argv[3] === "1"];
  play(seed, off).then((r) => { process.stdout.write(JSON.stringify({ ...r, shields: [...r.shields] }) + "\n"); }, (e) => { process.stderr.write(String((e && e.stack) || e)); process.exit(1); });
}

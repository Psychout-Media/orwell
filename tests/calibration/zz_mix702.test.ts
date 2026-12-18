import { it } from "vitest";
import { writeFileSync } from "node:fs";
import { playMixGame } from "../support/houseMixDriver";
it("mix", async () => {
  const from = Number(process.env.MFROM), to = Number(process.env.MTO); const scenes: unknown[] = [];
  for (let seed = from; seed < to; seed++) {
    const g = await playMixGame(seed, 1500, { advanceEvery: 6 });
    for (const sc of g.scenes) if (!sc.playerOut) scenes.push([seed, sc.week, sc.type, sc.action]);
  }
  writeFileSync(`${process.env.MOUT}/m${from}.json`, JSON.stringify({ scenes }));
}, 6_000_000);

import { describe, it, expect } from "vitest";
import { playMixGame } from "../support/houseMixDriver";

/** ORW-48 slice 0 (measure first): how often does a pair clash again, and about the same thing? A report only. Roles only. Run: FEUD_SEEDS=12 npx vitest run tests/calibration/feudRepeatReport48.test.ts */
type Ev = { id: string; type: string; content: string; witnessSet: string[]; initiator: string };
const SEEDS = Number(process.env.FEUD_SEEDS ?? 1);

describe("ORW-48: repeat clashes between the same pair", () => {
  it("reports conflict scenes per season and how many repeat the pair's last one", async () => {
    const total = { clashes: 0, pairs: 0, repeatPair: 0, sameWords: 0, pairs3: 0, weeks: 0 };
    for (let seed = 1; seed <= SEEDS; seed++) {
      let sess: unknown, week = 1;
      await playMixGame(seed, Number(process.env.FEUD_MESSAGES ?? 600), { advanceEvery: 6, stopAtWeek: 8, onStep: (s) => { sess = s; week = (s as { live?: { week?: number } }).live?.week ?? week; } });
      const s = sess as { record?: { events?: () => Ev[] } };
      const events = s.record?.events?.() ?? [];
      const names = /\b[A-Z][a-z'-]+(?: [A-Z][a-z'-]+)+\b/g;
      const last = new Map<string, string>(), count = new Map<string, number>();
      let n = 0, again = 0, same = 0;
      for (const e of events.filter((x) => x.type === "conflict" && x.id.startsWith("roomlife:"))) {
        const pair = [e.initiator, e.witnessSet.find((w) => w !== e.initiator && w !== "player") ?? "?"].sort().join("|");
        const words = e.content.replace(names, "X").replace(/ \((?:warm|cold|nervous|angry|playful)\)$/, "");
        const named = e.content.match(names) ?? [];
        const key = named.length >= 2 ? [...named.slice(0, 2)].sort().join("|") : pair;
        n++; if (last.has(key)) { again++; if (last.get(key) === words) same++; }
        last.set(key, words); count.set(key, (count.get(key) ?? 0) + 1);
      }
      const p3 = [...count.values()].filter((v) => v >= 3).length;
      console.log(`FEUD seed=${seed} weeks=${week} clashes=${n} pairs=${count.size} repeatSamePair=${again} sameWordsAsLast=${same} pairsWith3plus=${p3}`);
      total.clashes += n; total.pairs += count.size; total.repeatPair += again; total.sameWords += same; total.pairs3 += p3; total.weeks += week;
    }
    console.log(`FEUD TOTAL ${JSON.stringify(total)}`);
    expect(total.weeks).toBeGreaterThan(0);
  }, 3_600_000);
});

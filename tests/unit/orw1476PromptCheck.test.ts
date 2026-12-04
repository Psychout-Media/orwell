import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { checkPrompt, repairPrompt, PROMPT_RULES } from "../../src/domain/promptCheck";
import { buildPortraitPrompt } from "../../src/engine/portraitPrompts";
import { dealPortraitPlans } from "../../src/engine/shotCards";

// ORW-1476: the TypeScript half of the prompt check agrees with the Python half on the shared cases, and the engine's own photo prompt is run through it
// for the card shapes that have gone wrong. A hit that is still open on main is listed WITH its owner; an unlisted hit fails.
const FIX = JSON.parse(readFileSync(new URL("../fixtures/orw1476_prompt_check_cases.json", import.meta.url), "utf8")) as { cases: { name: string; text: string; hits: string[]; repaired: string }[] };

describe("ORW-1476 prompt check, TypeScript half", () => {
  it("finds the same hits and makes the same repairs as the Python half on every shared case", () => {
    expect(FIX.cases.length).toBeGreaterThanOrEqual(16);
    for (const c of FIX.cases) {
      expect(checkPrompt(c.text).map((h) => h.code), c.name).toEqual(c.hits);
      expect(repairPrompt(c.text), c.name).toBe(c.repaired);
    }
  });

  it("has a hit case for every rule in the table, and a repair that clears each hit", () => {
    const covered = new Set(FIX.cases.flatMap((c) => c.hits));
    for (const r of PROMPT_RULES) expect(covered.has(r.code), r.code).toBe(true);
    for (const c of FIX.cases.filter((x) => x.hits.length > 0)) expect(checkPrompt(c.repaired), c.name).toEqual([]);
  });

  it("the table mirror is the same file the Python half reads", () => {
    const a = readFileSync(new URL("../../src/domain/promptCheckRules.json", import.meta.url));
    const b = readFileSync(new URL("../../frontend/src/prompt_check_rules.json", import.meta.url));
    expect(a.equals(b)).toBe(true);
  });
});

const card = (over: Record<string, unknown> = {}) => ({
  age: 34, genderPresentation: "man" as const, presentation: "plain", vocation: "electrician", hometown: "Chelan, WA",
  physicalCharacteristics: { heightBuild: "average", skinTone: "fair", hair: "short hair", facialFeatures: "square jaw", distinguishingMark: "none notable", ageLook: "thirties",
    style: "plain", wardrobe: ["grey tee", "dark jeans"], photoHair: "short and combed", ...over },
});
const sheetFor = (c: ReturnType<typeof card>) => ({ id: "hg:1", name: "Namea Surnamea", age: c.age, genderPresentation: c.genderPresentation, vocation: c.vocation, hometown: c.hometown });

describe("ORW-1476 the engine's photo prompt, card shapes that went wrong", () => {
  // OPEN on main until PR 3820 (ORW-1456) lands: it narrows both by hand in portraitPrompts.ts. After it lands these two never hit; a listed rule that no longer hits is fine.
  const OPEN = new Set(["photo-gear-ban-vs-work-clothes", "photo-no-text-vs-signage"]);
  const shapes: Record<string, { wardrobe?: string[]; place?: string }> = {
    "plain clothes": {},
    "named work clothes (12-04 npc_12)": { wardrobe: ["short-sleeve navy work shirt", "faded gray work pants", "brown leather work boots"] },
    "a place with a hardware store and a bank clock (12-04 npc_9)": { place: "the main street of Chelan, a hardware store and a bank clock behind" },
    "a diner booth with a menu board": { place: "a diner booth, a menu board on the wall behind" },
    "a back garden": { place: "a back garden with a wooden fence" },
  };
  for (const [name, s] of Object.entries(shapes)) {
    it(`${name}: the prompt has no contradiction that is not listed as open`, () => {
      const c = card(s.wardrobe ? { wardrobe: s.wardrobe } : {});
      const plan = dealPortraitPlans([sheetFor(c)]).get("hg:1")!;
      const dealt = s.place ? { ...plan, shot: { ...plan.shot, place: s.place } } : plan;
      const p = buildPortraitPrompt("hg:1", "Namea Surnamea", c as never, "anchor", dealt).prompt;
      const hits = checkPrompt(p).map((h) => h.code);
      expect(hits.filter((h) => !OPEN.has(h)), p).toEqual([]);
      // whatever is open, the repair always settles it and keeps the card's words
      const fixed = repairPrompt(p);
      expect(checkPrompt(fixed)).toEqual([]);
      for (const w of s.wardrobe ?? []) expect(fixed).toContain(w);
    });
  }
});

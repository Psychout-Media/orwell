/**
 * ORW-1338 (Kevin 11-28): the cast photos read as caricatures and the people did not look like their jobs. The prompt now says how the job
 * shows (subtly: grooming, hands, how the dealt clothes are worn, the feel of the dealt place; never dressed up as the job), the manner from
 * the DEALT performance trait, and that the dealt expression, pose and face features are held at natural strength. String-level, deterministic:
 * no image and no model call. The ORW-480 deals stand untouched (setting, moment and prop are the dealt values, word for word).
 */
import { describe, expect, it } from "vitest";
import { buildCastPortraitPrompts, castSheetOf, NATURAL_STRENGTH, TRAIT_MANNER } from "../../src/engine/portraitPrompts";
import { dealPortraitPlans } from "../../src/engine/shotCards";

type G = "man" | "woman" | "nonbinary";
const look = (wardrobe: string[]) => ({
  heightBuild: "average height, medium build", skinTone: "medium", hair: "short dark hair", facialFeatures: "an oval face",
  distinguishingMark: "none notable", ageLook: "their age", style: "plain everyday", wardrobe,
});
const card = (id: string, name: string, age: number, g: G, vocation: string, label: string, read: string, demeanor: string, hometown: string, wardrobe: string[]) => ({
  id, name, appearance: "card", age, presentation: "plain", genderPresentation: g, vocation, hometown, demeanor,
  castingType: { label, read }, voiceEnergy: demeanor, physicalCharacteristics: look(wardrobe),
});

/** Six fixed cards: a reserved accountant, an outgoing bartender, a shy pharmacy technician, a guarded welder, a playful illustrator, a warm swim coach. */
const CARDS = [
  card("npc:1", "Fixa One", 44, "man", "staff accountant", "wallflower", "quiet and reserved", "reserved, measured, watchful", "Dayton, Ohio", ["light blue button-down shirt", "grey chinos"]),
  card("npc:2", "Fixb Two", 29, "woman", "sports bar bartender", "life of the party", "loud, animated, bubbly", "big laugh, chatty", "Riverview, Michigan", ["black zip hoodie", "light-wash jeans"]),
  card("npc:3", "Fixc Three", 58, "man", "pharmacy technician", "underdog", "shy and earnest", "gentle, tentative", "Poplar Bluff, Missouri", ["navy quarter-zip", "khakis"]),
  card("npc:4", "Fixd Four", 33, "man", "welder", "tough nut", "guarded, dry", "wary, clipped", "North Canton, Ohio", ["brown canvas jacket", "faded jeans"]),
  card("npc:5", "Fixe Five", 25, "nonbinary", "freelance editorial illustrator", "wildcard", "playful and restless", "teasing, mischief", "Portsmouth, Virginia", ["rust zip jacket", "cream tee"]),
  card("npc:6", "Fixf Six", 32, "woman", "youth swim coach", "sweetheart", "warm and kind", "soft, patient", "Pasadena, California", ["light-blue cotton button-down", "khaki chinos"]),
];
const EXPECT = {
  "npc:1": { job: "staff accountant", styling: "tidy, practical office-casual taste", place: "tidy and ordered", trait: "guarded" },
  "npc:2": { job: "sports bar bartender", styling: "sociable and casual", place: "lived-in and sociable", trait: "loud" },
  "npc:3": { job: "pharmacy technician", styling: "practical and tidy, short clean nails", place: "orderly and practical", trait: "shy" },
  "npc:4": { job: "welder", styling: "strong, capable hands, sturdy practical layers", place: "practical, things in everyday use", trait: "guarded" },
  "npc:5": { job: "freelance editorial illustrator", styling: "one personal, considered touch", place: "personal, things they chose or made", trait: "playful" },
  "npc:6": { job: "youth swim coach", styling: "an active build, athletic-casual taste", place: "lived-in by someone active", trait: "warm" },
} as const;

/** Wording that pushes a face or a body into a caricature: an over-strong intensity word, a costume, a stage performance. */
const CARICATURE = /\b(?:caricatur\w*|cartoon\w*|exaggerat\w*|costume\w*|full strength|theatrical\w*|dramatic\w*|over-the-top|larger[- ]than[- ]life|mugging|hammy|zany|wacky|stereotyp\w*|extreme\w*|intense(?:ly)? (?:stare|grin|glare)|power pose)\b/i;
/** The one sentence that names work gear only to forbid it; the rest of the prompt must not name any. */
const GEAR_BAN = "never a uniform, scrubs, apron, badge or work gear";
const WORK_GEAR = /\b(?:uniform|scrubs|apron|badge|lanyard|hard hat|tool belt|welding mask|stethoscope|whistle|name ?tag)\b/i;

describe("ORW-1338: each photo brief fits the person's job and personality, realistic rather than caricatured", () => {
  const prompts = buildCastPortraitPrompts(CARDS, "anchor");
  const plans = dealPortraitPlans(CARDS.map((c) => castSheetOf(c)));
  const byId = new Map(prompts.map((p) => [p.houseguestId, p.prompt]));

  it("builds all six", () => expect(prompts.length).toBe(6));

  for (const c of CARDS) {
    const e = EXPECT[c.id as keyof typeof EXPECT];
    it(`${c.id} (${e.job}): the job shows subtly in styling and setting, never as dress-up`, () => {
      const p = byId.get(c.id)!;
      expect(p).toContain(`a ${c.age}-year-old ${e.job} from ${c.hometown}`);
      expect(p).toMatch(/Their job shows only subtly[^.]*never dressed up as the job\./);
      expect(p).toContain(e.styling);
      expect(p).toContain(`the place feels ${e.place}`);
    });
    it(`${c.id}: the manner comes from the dealt trait (${e.trait}) and the expression is held at natural strength`, () => {
      const p = byId.get(c.id)!;
      const shot = plans.get(c.id)!.shot;
      expect(shot.trait).toBe(e.trait);
      expect(p).toContain(`Manner: ${TRAIT_MANNER[e.trait]}.`);
      expect(p).toContain(`${NATURAL_STRENGTH}.`);
    });
    it(`${c.id}: no caricature marker and no work gear; the ORW-480 dealt setting, moment and prop stand word for word`, () => {
      const p = byId.get(c.id)!;
      expect(p).not.toMatch(CARICATURE);
      expect(p.replace(GEAR_BAN, "")).not.toMatch(WORK_GEAR);
      const shot = plans.get(c.id)!.shot;
      expect(p).toContain(`Setting: ${shot.place}.`);
      expect(p).toContain(`The moment: ${shot.moment}.`);
      if (shot.prop !== undefined) expect(p).toContain(shot.prop);
    });
  }

  it("a reserved accountant and an outgoing bartender get different manners", () => {
    expect(byId.get("npc:1")).toContain("reserved and self-contained, a composed face, little gesture");
    expect(byId.get("npc:2")).toContain("outgoing and sociable, an open, lively face");
    expect(byId.get("npc:1")).not.toContain("outgoing and sociable");
  });

  it("the new sentences sit outside the span the authored photo brief replaces (Wearing ... Framing), so both paths keep them", () => {
    for (const p of prompts.map((x) => x.prompt)) {
      const span = /Wearing .*?(?=Framing, the same for the whole series:)/s.exec(p)![0];
      for (const s of ["Their job shows only subtly", "Manner: ", NATURAL_STRENGTH]) expect(span).not.toContain(s);
    }
  });
});

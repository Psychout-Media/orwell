import { dealBornAbroad } from "../../src/engine/bornAbroad";
import { describe, it, expect, vi } from "vitest";

// A played season mints its seed from OS entropy, and only an unseeded season draws the real name tables, so a seed cannot be passed in. Here the
// entropy itself is a fixed stream: on real entropy these ratios wandered past their ceilings at random and failed unrelated PRs (vocation 0.693 against 0.68).
vi.mock("node:crypto", async (importOriginal) => {
  const real = await importOriginal<typeof import("node:crypto")>();
  let state = 508;
  const next = (): number => { // mulberry32
    state = (state + 0x6d2b79f5) | 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return (t ^ (t >>> 14)) >>> 0;
  };
  return { ...real, randomBytes: (n: number) => Buffer.from(Array.from({ length: n }, () => next() & 0xff)) };
});
import { SeededRandom } from "../../src/adapters/random/SeededRandom";
import { generateHouse } from "../../src/engine/characterFactory";
import { generateCastDeepLayer } from "../../src/engine/deepProfile";
import { generateDiversityLayer } from "../../src/engine/diversity";
import { GameSessionAdapter } from "../../src/adapters/engine/GameSessionAdapter";
import table from "../../src/domain/poolRecurrence.json";
import { SEEDS, measure, type Cast } from "../support/castRecurrence";

// ORW-508 ratchet: how much does each player-facing card field repeat inside a cast and from one season to the
// next? Over 200 seeded casts of 15, every field in src/domain/poolRecurrence.json must be no worse than its
// recorded ceiling. A fix that widens a field lowers its ceiling in the same PR; nothing may creep back.
// distinguishingMark counts named marks only ("none notable" is the plain majority by design).


export function castOf(seed: number): Cast {
  const { npcs } = generateHouse(new SeededRandom(seed));
  const layer = generateCastDeepLayer(seed, npcs);
  const div = generateDiversityLayer(seed, npcs);
  const c: Cast = {};
  const push = (k: string, v: unknown): void => { if (v !== undefined && v !== null && v !== "") (c[k] ??= []).push(String(v)); };
  for (const n of npcs) {
    const ch = n.character; const pub = layer.public[n.id]!; const pc = pub.physicalCharacteristics; const hid = layer.hidden[n.id]!;
    const [given, ...rest] = n.name.split(" ");
    push("name.given", given); push("name.surname", rest.join(" "));
    push("vocation", ch.vocation); push("hometown", ch.hometown); push("hometown.state", String(ch.hometown).split(", ").pop());
    push("demeanor", ch.demeanor); push("age", ch.age);
    if (!/^none\b/i.test(String(pc.distinguishingMark))) push("phys.distinguishingMark", pc.distinguishingMark); push("phys.facialFeatures", pc.facialFeatures); push("phys.style", pc.style);
    push("castingType.read", pub.castingType.read);
    push("phys.skinTone", pc.skinTone); push("phys.heightBuild", pc.heightBuild); push("phys.hair", pc.hair); push("phys.ageLook", pc.ageLook);
    const m = pub.biography.match(/^Outside the house, they are (.*?) who (.*?) (and .*?)\. (.*)$/);
    if (m) { push("bio.root", m[2]); push("bio.drive", m[3]); push("bio.closer", m[4]); }
    push("bio.combo", `${m?.[2]}|${m?.[3]}|${m?.[4]}`);
    push("look.combo", [pc.heightBuild, pc.skinTone, pc.hair, pc.facialFeatures, pc.style, pc.ageLook].join("|"));
    push("castingType.label", pub.castingType.label);
    const v = ch.voice;
    if (v) { for (const k of ["register", "rhythm", "energy", "directness", "humor", "stressTell", "signature"] as const) push(`voice.${k}`, v[k]); for (const l of v.lexicon ?? []) push("voice.lexicon", l); push("voice.combo", [v.register, v.rhythm, v.energy, v.directness, v.humor, v.stressTell, v.signature].join("|")); }
    push("hidden.dayOnePerception", hid.dayOnePerception?.read);
    for (const h of ch.hiddenElements ?? []) push("hiddenElement.detail", h.detail);
    const d = div.public[n.id]; if (d) push("ethnicity", (d as unknown as { ethnicity?: unknown }).ethnicity);
    if (d) push("bornAbroad.place", dealBornAbroad(seed, n.id, d.ethnicity, d.age)?.place); // ORW-1423: dealt from the final heritage and age, as the adapter does
  }
  return c;
}


describe("ORW-508 recurrence ratchet (200 seeded casts)", () => {
  const casts = SEEDS.map(castOf);
  for (const [field, t] of Object.entries(table.fields)) {
    it(`${field}: no worse than its ceiling (measured ${t.measured.distinct} distinct, top ${(t.measured.topShare * 100).toFixed(1)}%)`, () => {
      const m = measure(casts, field);
      expect(m.distinct, "distinct values").toBeGreaterThanOrEqual(t.floorDistinct);
      expect(m.topShare, "most common value's share").toBeLessThanOrEqual(t.maxTopShare);
      expect(m.castPresenceMax, "share of casts holding the most common value").toBeLessThanOrEqual(t.maxCastPresence);
      expect(m.sharedConsecutive, "values shared by two consecutive casts").toBeLessThanOrEqual(t.maxSharedConsecutive);
    });
  }
  it("the table records a target no looser than its ceiling and the before numbers", () => {
    for (const [f, t] of Object.entries(table.fields)) {
      expect(t.target.distinct, f).toBeGreaterThanOrEqual(t.floorDistinct);
      expect(t.before.distinct, f).toBeGreaterThan(0);
    }
  });
});

describe("ORW-508 recurrence ratchet, played-season casts (the real name, town and job tables)", () => {
  const played = table.played;
  const casts: Cast[] = Array.from({ length: played.casts }, () => {
    const house = new GameSessionAdapter().preSeedCast({}).house as unknown as Array<{ name: string; vocation?: string; hometown?: string }>;
    return {
      "name.given": house.map((h) => h.name.split(" ")[0]!),
      "name.surname": house.map((h) => h.name.split(" ").slice(1).join(" ")),
      hometown: house.map((h) => h.hometown!),
      vocation: house.map((h) => h.vocation!),
    };
  });
  for (const [field, t] of Object.entries(played.fields)) {
    it(`${field}: no worse than its ceiling on ${played.casts} played casts (before: ${t.before.distinct} distinct)`, () => {
      const m = measure(casts, field);
      expect(m.distinct, "distinct values").toBeGreaterThanOrEqual(t.floorDistinct);
      expect(m.topShare, "most common value's share").toBeLessThanOrEqual(t.maxTopShare);
      expect(m.castPresenceMax, "share of casts holding the most common value").toBeLessThanOrEqual(t.maxCastPresence);
      expect(m.sharedConsecutive, "values shared by two consecutive casts").toBeLessThanOrEqual(t.maxSharedConsecutive);
    });
  }
});

// Coverage: every player-facing card field the engine deals is either held to a ceiling in the table or named here with the reason it is not
// (a closed mechanic selector, a number, or a value the table measures under another key). A new dealt field that is in neither fails.
const NOT_RECURRENCE_TABLE: Record<string, string> = {
  archetype: "closed mechanic id (12 game roles the rules branch on); the card text is authored per person", strategyStyle: "closed mechanic id (6 play styles the AI branches on)",
  background: "the vocation sentence; held under vocation", presentation: "held under phys.style (style = the presentation family's sample)",
  "castingType.read": "the read line of the casting type; held under castingType.label (one type, one read)",
};
describe("ORW-508 ratchet covers every player-facing dealt value", () => {
  it("every key the cast card carries has a ceiling in the table, or a named reason it has none", () => {
    const keys = new Set(SEEDS.slice(0, 20).flatMap((s) => Object.keys(castOf(s))));
    const known = new Set([...Object.keys(table.fields), ...Object.keys(NOT_RECURRENCE_TABLE)]);
    for (const k of keys) expect(known.has(k), `${k} is dealt on the card but not measured in poolRecurrence.json`).toBe(true);
    for (const k of Object.keys(table.fields)) expect(keys.has(k), `${k} is in the table but castOf no longer produces it`).toBe(true);
  });
  it("every string field on the character and the physical facet is read by castOf (a new dealt field must be added to it)", () => {
    const { npcs } = generateHouse(new SeededRandom(1000));
    const layer = generateCastDeepLayer(1000, npcs);
    const n = npcs[0]!;
    const read = new Set(["name", "vocation", "hometown", "demeanor", "age", "archetype", "strategyStyle", "background", "presentation", "voice", "hiddenElements", "ethnicity"]);
    const ignored = new Set(["stats", "influence", "id", "appearance", "genderPresentation", "gender", "pronouns", "traits", "relationships", "hiddenElementsRaw"]); // numbers, ids and prose assembled from the fields measured above
    for (const [k, v] of Object.entries(n.character)) if (typeof v === "string") expect(read.has(k) || ignored.has(k), `character.${k} is a dealt string not in the ratchet`).toBe(true);
    for (const k of Object.keys(layer.public[n.id]!.physicalCharacteristics)) expect(table.fields[`phys.${k}` as keyof typeof table.fields] !== undefined || k === "onCamera" || k === "wardrobe" || k === "lookSignature", `physicalCharacteristics.${k} is not in the ratchet`).toBe(true);
  });
});

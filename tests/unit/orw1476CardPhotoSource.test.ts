import { describe, it, expect } from "vitest";
import { buildPortraitPrompt } from "../../src/engine/portraitPrompts";
import { dealPortraitPlans } from "../../src/engine/shotCards";

// ORW-1476, one source of truth for what a card shows and what its photo is asked for. For each card shape the photo prompt is built, and every look field the
// player can read (the clothes, the shoot-day hair, the hat, the place, the signature, the on-camera line) must be in the prompt OR have a named, written reason
// for being absent. A reason that is no longer true fails too, so the list stays honest. This pins today's behaviour: photos do not change (ORW-441 stands).
const REASONS: Record<string, string> = {
  "signature-not-sent": "ORW-1476: lookSignature is never sent to the image model: sending it changes every cast's photos, so it is an owner call behind a setting that is off (a separate step for the photo lane, see the card)",
  "dealt-moment-stands": "ORW-441: inside a cast deal the dealt moment stands (one pose per person, spread across the cast), so the card's own on-camera line is not asked for",
  "hat-indoors": "INDOOR_OUT_RE in portraitPrompts.ts: hats, scarves, gloves and heavy outerwear only outdoors",
  "work-gear-piece": "WORK_GEAR_RE in portraitPrompts.ts: a badge, lanyard, scrubs, apron or uniform is never passed on",
};

interface Shape { name: string; look: Record<string, unknown>; outdoor?: boolean; alone?: boolean; absent: Record<string, string> }
const BASE = { heightBuild: "average", skinTone: "fair", hair: "short hair", facialFeatures: "square jaw", distinguishingMark: "none notable", ageLook: "thirties", style: "plain" };
const SHAPES: Shape[] = [
  { name: "a cast card with clothes, hair, signature and an own on-camera line", look: { wardrobe: ["grey tee", "dark jeans"], photoHair: "short and combed", lookSignature: "round wire glasses", onCamera: "Arms folded, eyes past the lens, a guarded half smile." },
    absent: { lookSignature: "signature-not-sent", onCamera: "dealt-moment-stands" } },
  { name: "the same card dealt alone: the own moment is kept", look: { wardrobe: ["grey tee", "dark jeans"], photoHair: "short and combed", onCamera: "Arms folded, eyes past the lens, a guarded half smile." }, alone: true, absent: {} },
  { name: "a hat on a card whose dealt place is indoors", look: { wardrobe: ["grey wool beanie", "dark jeans"], photoHair: "short and combed" }, outdoor: false, absent: { hat: "hat-indoors" } },
  { name: "a hat on a card whose dealt place is outdoors", look: { wardrobe: ["grey wool beanie", "dark jeans"], photoHair: "short and combed" }, outdoor: true, absent: {} },
  { name: "a work badge in the wardrobe", look: { wardrobe: ["grey tee", "faded lanyard", "dark jeans"], photoHair: "short and combed" }, absent: { badge: "work-gear-piece" } },
  { name: "clothes the card names as work clothes", look: { wardrobe: ["navy work shirt", "gray work pants"], photoHair: "short and combed" }, absent: {} },
  { name: "no wardrobe: the style line stands in", look: { style: "plain linen and canvas", photoHair: "short and combed" }, absent: {} },
];

describe("ORW-1476 every look field a card shows is in its photo prompt or has a written reason", () => {
  it("every reason is written out in full", () => {
    for (const [k, v] of Object.entries(REASONS)) expect(v.length, k).toBeGreaterThan(40);
  });
  for (const s of SHAPES) {
    it(s.name, () => {
      const pc: Record<string, unknown> = { ...BASE, ...s.look };
      const facets = { age: 34, genderPresentation: "man" as const, presentation: "plain", vocation: "electrician", hometown: "Chelan, WA", physicalCharacteristics: pc };
      const sheet = { id: "hg:1", name: "Namea Surnamea", age: 34, genderPresentation: "man" as const, vocation: "electrician", hometown: "Chelan, WA" };
      let plan = s.alone ? undefined : dealPortraitPlans([sheet]).get("hg:1")!;
      if (plan && s.outdoor !== undefined) plan = { ...plan, shot: { ...plan.shot, outdoor: s.outdoor } };
      const p = buildPortraitPrompt("hg:1", "Namea Surnamea", facets as never, "anchor", plan).prompt;
      const low = p.toLowerCase();
      const place = plan ? plan.shot.place : undefined;
      // the readable fields of this card and where each should show in the prompt
      const fields: Record<string, boolean> = {
        place: place === undefined ? low.includes("setting:") : low.includes(place.toLowerCase()),
        hair: p.includes(String(pc.photoHair ?? "")) || pc.photoHair === undefined,
      };
      for (const piece of (pc.wardrobe as string[] | undefined) ?? []) {
        const key = /beanie/.test(piece) ? "hat" : /lanyard/.test(piece) ? "badge" : `clothes:${piece}`;
        fields[key] = low.includes(piece.toLowerCase());
      }
      if (pc.wardrobe === undefined) fields["style"] = low.includes(String(pc.style).toLowerCase());
      if (pc.lookSignature !== undefined) fields["lookSignature"] = low.includes(String(pc.lookSignature).toLowerCase());
      if (pc.onCamera !== undefined) fields["onCamera"] = low.includes("arms folded");
      for (const [field, shown] of Object.entries(fields)) {
        const reason = s.absent[field];
        if (shown) expect(reason, `${field} is in the prompt, so its listed reason is stale`).toBeUndefined();
        else {
          expect(reason, `${field} is shown on the card but absent from the photo prompt, with no named reason`).toBeDefined();
          expect(REASONS[reason as string], `${field}: unknown reason ${reason}`).toBeDefined();
        }
      }
      for (const field of Object.keys(s.absent)) expect(Object.keys(fields), `${field} listed absent but not a field of this card`).toContain(field);
    });
  }

  // READY TO TURN ON (ORW-1476, the photo lane): when the photo prompt can carry the signature behind a setting that is off by default, this is the test that
  // pins it: off, the prompt is today's prompt; on, the signature is in it and the "signature-not-sent" reason goes. It needs one option on buildPortraitPrompt,
  // which PR 3820 holds open, so it stays skipped until that lane lands the option (exact change on ORW-1476).
  it.skip("with the send-the-signature setting on, the signature is in the prompt; off, nothing changes", () => {
    /* buildPortraitPrompt(..., { sendSignature: true }).prompt contains the card's lookSignature; with the option absent the prompt equals today's. */
  });
});

// ORW-1456: two photo-brief causes of failed checks on 12-04, rebuilt from the season's real cards (wording only).
//  - npc:12: "Wearing short-sleeve navy work shirt, faded gray work pants, brown leather work boots, ... never ... work gear": the photo
//    put another shirt over the navy work shirt and failed wrong-clothes twice.
//  - npc:9: "Setting: the main street of ..., a hardware store and a bank clock behind": the first photo failed text-or-logo.
import { describe, it, expect } from "vitest";
import { buildPortraitPrompt, NO_LETTERING } from "../../src/engine/portraitPrompts";
import { dealPortraitPlans, PLACES, placeText } from "../../src/engine/shotCards";

const facets = (wardrobe: string[]) => ({
  appearance: "a broad man", age: 25, presentation: "plain", genderPresentation: "man" as const, vocation: "salvage yard operator",
  hometown: "League City, Texas",
  physicalCharacteristics: { heightBuild: "heavyset", skinTone: "olive", hair: "short black hair", facialFeatures: "an oval face", distinguishingMark: "none notable",
    ageLook: "mid-twenties", style: wardrobe.join(", "), wardrobe },
});

function promptFor(wardrobe: string[], place?: string): string {
  const f = facets(wardrobe);
  const plan = dealPortraitPlans([{ id: "npc:12", name: "Sam", age: 25, genderPresentation: "man", vocation: f.vocation, hometown: f.hometown }]).get("npc:12")!;
  const p = place === undefined ? plan : { ...plan, shot: { ...plan.shot, place, outdoor: true } };
  return buildPortraitPrompt("npc:12", "Sam", f, "", p).prompt;
}

describe("ORW-1456: the photo brief does not contradict itself", () => {
  it("clothes the card names as work clothes are not banned as work gear in the same sentence", () => {
    const p = promptFor(["short-sleeve navy work shirt", "faded gray work pants", "brown leather work boots"]);
    expect(p).toContain("Wearing short-sleeve navy work shirt, faded gray work pants, brown leather work boots");
    expect(p).not.toMatch(/work gear/);
    expect(p).toMatch(/never a uniform, scrubs, apron, badge or safety gear/);
  });

  it("ordinary clothes keep the work-gear ban as before", () => {
    const p = promptFor(["faded green zip-up hoodie", "baggy light-wash jeans"]);
    expect(p).toMatch(/never a uniform, scrubs, apron, badge or work gear\./);
  });

  it("a place with signs behind the person says no readable lettering; a place without signs does not", () => {
    const street = promptFor(["plain green button-up shirt"], "the main street of Pioneer Village, KY, a hardware store and a bank clock behind");
    expect(street).toContain(`Setting: the main street of Pioneer Village, KY, a hardware store and a bank clock behind. ${NO_LETTERING}.`);
    const yard = promptFor(["plain green button-up shirt"], "the back yard of the person's home in League City, TX, a chain-link fence and a shed behind");
    expect(yard).not.toContain(NO_LETTERING);
  });

  it("every place detail that names a sign, menu, board or shopfront gets the line", () => {
    const signy = /\b(?:sign|menu|board|flyers|shopfronts|store|shop window|bank|scoreboard|marker)\b/i;
    for (const place of PLACES) {
      for (let k = 0; k < (place.details?.length ?? 1); k++) {
        const text = placeText(place, "Pioneer Village, Kentucky", k);
        if (!signy.test(text)) continue;
        expect(promptFor(["plain shirt"], text)).toContain(NO_LETTERING);
      }
    }
  });
});

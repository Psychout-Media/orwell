import { describe, it, expect } from "vitest";
import { matchBedLayout, acceptHouseThemeDraft } from "../../src/engine/roomLabels";
import { BEDROOM_LAYOUT, spotsIn } from "../../src/engine/data/bedrooms";
import { HOUSE_THEMES } from "../../src/engine/data/houseThemes";
import { HOUSE_ROOMS } from "../../src/domain/house";

/** ORW-1161: a room's description said five slim beds while the layout holds one double and three singles. */
describe("a bedroom's look matches its beds", () => {
  it("drops a bed count the room does not have, and keeps the rest of the line", () => {
    expect(matchBedLayout("bedroom-c", "Five slim beds under a low beam, and a rusted anchor.")).toBe("Beds under a low beam, and a rusted anchor.");
    expect(matchBedLayout("bedroom-c", "Gold lamps over five slim wooden beds.")).toBe("Gold lamps over wooden beds.");
    expect(matchBedLayout("bedroom-c", "Beds for six under paper lanterns.")).toBe("Beds for five under paper lanterns.");
  });

  it("leaves a true count alone", () => {
    for (const spec of BEDROOM_LAYOUT) {
      const words = ["one", "two", "three", "four", "five", "six"];
      const line = `${words[spec.singles + spec.doubles - 1]} beds and soft light, beds for ${words[spotsIn(spec) - 1]}.`;
      expect(matchBedLayout(spec.room, line)).toBe(line);
    }
  });

  it("changes none of the library's own looks", () => {
    for (const t of HOUSE_THEMES) for (const r of HOUSE_ROOMS) expect(matchBedLayout(r, t.rooms[r].look), `${t.id} ${r}`).toBe(t.rooms[r].look);
  });

  it("repairs an authored draft as it is accepted", () => {
    const rooms = Object.fromEntries(HOUSE_ROOMS.map((r, i) => [r, { name: `the quartz ${i} nook`, look: "Quartz walls and a pale lamp in every corner." }]));
    rooms["bedroom-c"] = { name: "the quartz sleeping nook", look: "Five slim beds between quartz pillars and pale lamps." };
    const got = acceptHouseThemeDraft({ name: "Quartz Hollow", pitch: "A house cut from pale quartz, lit from within.", rooms });
    expect(got.accepted).toBe(true);
    if (got.accepted) expect(got.theme!.rooms["bedroom-c"].look).toBe("Beds between quartz pillars and pale lamps.");
  });
});

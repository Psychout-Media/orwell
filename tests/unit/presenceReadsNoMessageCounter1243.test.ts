import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";

/**
 * ORW-1243 (TC-2.3, acceptance 3): nothing on the presence or house-tour path reads a count of messages. A houseguest's move comes from game minutes and events; the message counter only ever names the CURRENT message (a stamp), never a number that grows with typing.
 * Source pin: the presence module, the tour module and the tour placement carry no `seenMessageIds.length` / message-count read.
 */
const read = (p: string): string => readFileSync(p, "utf8");
const COUNTER = /seenMessageIds\.length(?!\s*>\s*0)|messageCount|msgCount|playerMessages\.length|arrivalCount/;

describe("ORW-1243: the presence and tour paths read no message counter", () => {
  it("presence.ts and houseTour.ts have none", () => {
    for (const f of ["src/engine/presence.ts", "src/engine/houseTour.ts"]) expect(read(f), f).not.toMatch(COUNTER);
  });
  it("the tour placement in the session has none", () => {
    const src = read("src/adapters/engine/GameSessionAdapter.ts");
    const i = src.indexOf("private applyTourPlacement(): void {");
    expect(i).toBeGreaterThan(0);
    const body = src.slice(i, src.indexOf("\n  }\n", i));
    expect(body).not.toMatch(COUNTER);
  });
  it("control: the pattern does catch a message-count read", () => {
    expect("const k = `${seed}:${this.seenMessageIds.length}`").toMatch(COUNTER);
    expect("if (this.seenMessageIds.length > 0)").not.toMatch(COUNTER);
  });
});

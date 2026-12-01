import { describe, it, expect } from "vitest";
import { confideRisk, CONFIDE_RISK_AT_DEFAULT } from "../../src/engine/disclosureRoute";
import { severityOf } from "../../src/engine/leverage";

/** ORW-801: the cost of telling a pressed confidence follows the held secret's public severity (its kind), the same read dodging's stakes use; the default kind keeps the old 0.3. Roles only. */
describe("ORW-801 confideRisk", () => {
  it("the default severity costs exactly the old literal; a graver secret costs more, a lighter one less; bounded", () => {
    expect(confideRisk(undefined)).toBeCloseTo(CONFIDE_RISK_AT_DEFAULT, 12);
    expect(confideRisk("trigger")).toBeCloseTo(CONFIDE_RISK_AT_DEFAULT, 12);
    expect(confideRisk("secret-motive")).toBeGreaterThan(confideRisk(undefined));
    expect(confideRisk("concealed-aptitude")).toBeLessThan(confideRisk(undefined));
    for (const k of ["secret-motive", "divergent-persona", "pre-game-tie", "concealed-aptitude"] as const) {
      expect(confideRisk(k)).toBeGreaterThanOrEqual(0); expect(confideRisk(k)).toBeLessThanOrEqual(1);
      expect(Math.sign(confideRisk(k) - CONFIDE_RISK_AT_DEFAULT)).toBe(Math.sign(severityOf(k) - severityOf(undefined)));
    }
  });
});

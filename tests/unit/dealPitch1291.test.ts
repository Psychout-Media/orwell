import { describe, expect, it } from "vitest";
import { playDealsGame } from "../support/npcDealsDriver";
import { withoutDealConsent } from "../../src/engine/dealPitch";
import { renderGameContext } from "../../src/engine/momentPrompts";
import type { GameStateView } from "../../src/ports/GameSession";

/** ORW-1291 (TC-3.3 criterion 3, behind ORWELL_READING_CALL): `dealConsent` reaches the narrator only on a turn the reading says had a pitch. Roles only. */
type Sess = { getMomentPrompt(req: { dealPitch?: boolean }): { systemPrompt: string }; live?: { playedGame?: boolean } };
const view = (consent: string | undefined): GameStateView => ({ started: true, player: { id: "p", name: "Role P", status: "active" }, house: [], week: 3, phase: "eviction", presentKnowledge: [{ id: "a", name: "Role A", knows: [], suspects: [], ...(consent ? { dealConsent: consent } : {}) }] } as unknown as GameStateView);

describe("ORW-1291: a turn with no pitch carries no dealConsent", () => {
  it("withoutDealConsent removes the label from every present houseguest and keeps the rest", () => {
    const out = withoutDealConsent(view("will-decline"));
    expect(out.presentKnowledge?.[0]).toEqual({ id: "a", name: "Role A", knows: [], suspects: [] });
    expect(renderGameContext(view("will-decline"))).toContain("dealConsent");
    expect(renderGameContext(out)).not.toContain("dealConsent");
  });
  it("a view with no label comes back as the same object", () => {
    const v = view(undefined);
    expect(withoutDealConsent(v)).toBe(v);
  });
  it("through the real session: absent, true and false all leave a prompt with no label byte-identical", async () => {
    const g = await playDealsGame(3, 400, { until: (x) => (x.session as unknown as Sess).live?.playedGame === true && x.week() >= 2 });
    const s = g.session as unknown as Sess;
    const base = s.getMomentPrompt({}).systemPrompt;
    expect(s.getMomentPrompt({ dealPitch: true }).systemPrompt).toBe(base);
    expect(s.getMomentPrompt({ dealPitch: false }).systemPrompt).toBe(base);
  }, 600000);
});

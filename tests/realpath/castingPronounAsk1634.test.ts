import { describe, it, expect } from "vitest";
import { composeRuntime } from "../../src/composition/runtime";

/**
 * ORW-1634: the casting pronoun ask, reached through the player channel the front end uses (no direct castingStatusOf call). A fresh interview that has a name but no
 * pronouns on file carries the ask on the board and in the producer's moment prompt; a stated answer or a skip ends it. With ORWELL_CASTING_PRONOUN_ASK=0 the ask is
 * never raised (the switch is read when the engine module loads, so the off run is a separate process). Roles only.
 */
describe("casting pronoun ask, through the player channel", () => {
  it("asks once while none are on file, and the answer ends the ask", async () => {
    const rt = composeRuntime({ seed: 5 });
    const call = (n: string, a: Record<string, unknown> = {}): Promise<any> => rt.registry.resolver()("player", "pronoun-ask-1634").callTool(n, a) as Promise<any>;
    const prompt = async (): Promise<string> => String((await call("getMomentPrompt", {})).systemPrompt);

    const named = await call("updateCasting", { playerName: "The Player" });
    expect(named.askPronouns).toBe(true);
    expect((await call("getGameState")).casting.askPronouns).toBe(true);
    expect(await prompt()).toContain("PRONOUNS: not on file");

    const said = await call("updateCasting", { genderPresentation: "nonbinary" });
    expect(said.askPronouns).toBeUndefined();
    const after = await prompt();
    expect(after).not.toContain("PRONOUNS: not on file");
    expect(after).toContain("PRONOUN LOCK: the player uses they/them.");
  });
});

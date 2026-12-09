import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { tokenPostureLine } from "../../src/composition/tokenPosture";

// ORW-241 (27a): the engine says at startup whether its two secrets are set, never what they are. Made-up values only.
describe("the engine's token posture line", () => {
  it("names each secret present or absent and carries no part of a value", () => {
    const secret = "f00dfeedcafe1234deadbeef5678abcd";
    const admin = "0123456789abcdef0123456789abcdef";
    const line = tokenPostureLine(secret, admin);
    expect(line).toBe("[orwell] engine token: present; admin token: present");
    for (const v of [secret, admin]) for (let i = 0; i + 6 <= v.length; i++) expect(line).not.toContain(v.slice(i, i + 6));
    expect(line).not.toMatch(/\d{2,}/);
  });

  it("an unset or empty secret is absent", () => {
    expect(tokenPostureLine(undefined, undefined)).toBe("[orwell] engine token: absent; admin token: absent");
    expect(tokenPostureLine("", "x")).toBe("[orwell] engine token: absent; admin token: present");
  });

  it("the engine logs it at startup, from the same variables it serves with", () => {
    const main = readFileSync(new URL("../../src/main.ts", import.meta.url), "utf8");
    expect(main).toMatch(/console\.log\(tokenPostureLine\(token, adminToken\)\)/);
  });
});

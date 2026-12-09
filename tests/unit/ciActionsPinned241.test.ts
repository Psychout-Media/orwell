import { describe, it, expect } from "vitest";
import { readFileSync, readdirSync, existsSync } from "node:fs";
import { join } from "node:path";

// ORW-241 (owner decision 12-09): every external GitHub Action is pinned to a full commit SHA with its release as a comment, so a
// moved tag cannot change what CI runs. Local composite actions (./.github/actions/...) are this repo's own code and are not pinned.
const ROOT = new URL("../../", import.meta.url).pathname;
function files(): string[] {
  const wf = join(ROOT, ".github/workflows");
  const out = readdirSync(wf).filter((f) => /\.ya?ml$/.test(f)).map((f) => join(wf, f));
  const act = join(ROOT, ".github/actions");
  if (existsSync(act)) for (const d of readdirSync(act)) for (const n of ["action.yml", "action.yaml"]) if (existsSync(join(act, d, n))) out.push(join(act, d, n));
  return out;
}

describe("GitHub Actions are pinned by commit", () => {
  it("every external `uses:` names a 40-character SHA and its release", () => {
    const bad: string[] = [];
    let seen = 0;
    for (const f of files()) {
      for (const line of readFileSync(f, "utf8").split("\n")) {
        const m = line.match(/^\s*(?:-\s*)?uses:\s*([^\s#]+)(.*)$/);
        if (!m || m[1]!.startsWith("./")) continue;
        seen++;
        if (!/@[0-9a-f]{40}$/.test(m[1]!) || !/#\s*v\d+\.\d+\.\d+/.test(m[2]!)) bad.push(`${f.slice(ROOT.length)}: ${line.trim()}`);
      }
    }
    expect(seen, "the scan found the workflows' actions").toBeGreaterThan(50);
    expect(bad).toEqual([]);
  });
});

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const read = (p: string): string => readFileSync(fileURLToPath(new URL(`../../${p}`, import.meta.url)), "utf8");

describe("ORW-239: every run scans its new commits for secrets", () => {
  const ci = read(".github/workflows/ci.yml");
  const job = ci.slice(ci.indexOf("\n  backlog-whole:\n"), ci.indexOf("\n  ci-gate:\n"));

  it("the scan runs in an always-run job the required check waits for, with the history it needs", () => {
    expect(job).toContain("run: bash ci/secret-scan.sh");
    expect(job).toContain("fetch-depth: 0");
    expect(job).not.toContain("continue-on-error");
    expect(job).not.toMatch(/^\s+if:/m);
    expect(ci.slice(ci.indexOf("\n  ci-gate:\n"))).toContain("- backlog-whole");
  });

  it("the scanner is pinned and checksummed, redacts values and its failure is not swallowed", () => {
    const script = read("ci/secret-scan.sh");
    expect(job).toMatch(/GITLEAKS_SHA256: "[0-9a-f]{64}"/);
    expect(script).toContain("sha256sum -c");
    expect(script).toContain("--redact=100");
    expect(script).toContain("set -euo pipefail");
    expect(script).not.toContain("|| true");
  });
});

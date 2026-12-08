#!/usr/bin/env node
// ORW-1329 (TC-7.5) acceptance 2: for each manifest entry, take the rule out of the file that holds it, run its linked test (vitest, or pytest for frontend/tests/*.py), and require that it FAILS;
// the file is always restored. No entries, nothing to run.
import { readFileSync, writeFileSync } from "node:fs";
import { resolve, join } from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { loadRepo, withoutRule, withoutSectionRule, allSections, ruleLines, RULES_FILE } from "./narrator_rules.mjs";

const root = resolve(fileURLToPath(new URL(".", import.meta.url)), "..");
const { src, manifest } = loadRepo(root);
const sections = manifest.length ? allSections(root) : [];
let bad = 0;
for (const e of manifest) {
  const inBase = ruleLines(src).some((l) => l.includes(e.rule));
  const rel = inBase ? RULES_FILE : sections.find((s) => s.lines.some((l) => l.includes(e.rule)))?.file;
  if (!rel) { console.error(`::error::${e.id}: its rule text is in no narrator rule section (stale entry)`); bad = 1; continue; }
  const file = join(root, rel);
  const original = readFileSync(file, "utf8");
  const python = e.test.endsWith(".py");
  let r;
  try {
    writeFileSync(file, inBase ? withoutRule(original, e.rule) : withoutSectionRule(original, sections.filter((s) => s.file === rel), e.rule));
    r = python
      ? spawnSync(process.env.PYTHON || "python3", ["-m", "pytest", "-q", "-p", "no:cacheprovider", e.test.replace(/^frontend\//, "")], { cwd: join(root, "frontend"), encoding: "utf8" })
      : spawnSync("npx", ["vitest", "run", e.test], { cwd: root, encoding: "utf8" });
  } finally { writeFileSync(file, original); }
  // pytest: only 1 means "a test failed" (a missing pytest or an uncollected file proves nothing).
  if (python && r.status !== 0 && r.status !== 1) { console.error(`::error::${e.id}: ${e.test} did not run (pytest exit ${r.status}): ${(r.stderr || r.stdout).slice(-300)}`); bad = 1; }
  else if (r.status === 0) { console.error(`::error::${e.id}: ${e.test} still passes with the rule removed, so it does not prove the rule (TC-7.5)`); bad = 1; }
  else console.log(`${e.id}: ${e.test} fails without the rule`);
}
process.exit(bad);

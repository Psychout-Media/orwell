#!/usr/bin/env node
// ORW-1329 (TC-7.5): fail a change that adds or edits a narrator rule line with no manifest entry. `--write-baseline` re-fingerprints the current text (only for a deliberate TC-7.3 review that removes rules).
import { writeFileSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { checkRepo, ruleLines, fingerprint, allSections, RULES_FILE } from "./narrator_rules.mjs";

const root = resolve(fileURLToPath(new URL(".", import.meta.url)), "..");
if (process.argv.includes("--write-baseline")) {
  const lines = [...ruleLines(readFileSync(resolve(root, RULES_FILE), "utf8")), ...allSections(root).flatMap((s) => s.lines)].filter((l) => l.trim()).map(fingerprint);
  writeFileSync(resolve(root, "ci", "narrator_rules_baseline.json"), JSON.stringify({ about: "ORW-1329: fingerprints of the narrator rule lines that existed when the rule-needs-a-test check landed. Never add to it: a new rule goes in narrator_rules_manifest.json with its test.", lines: [...new Set(lines)].sort() }, null, 1) + "\n");
  console.log(`baseline written: ${lines.length} lines`);
  process.exit(0);
}
const errors = checkRepo(root);
for (const e of errors) console.error(`::error::${e}`);
if (errors.length) process.exit(1);
console.log("narrator rules: every line is baseline or has a manifest test");

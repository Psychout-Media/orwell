#!/usr/bin/env node
// ORW-1329 (TC-7.5) acceptance 2: for each manifest entry, take the rule out of src/engine/momentPrompts.ts, run its linked test, and require that it FAILS; the file is always restored. No entries, nothing to run.
import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { loadRepo, withoutRule, RULES_FILE } from "./narrator_rules.mjs";

const root = resolve(fileURLToPath(new URL(".", import.meta.url)), "..");
const file = resolve(root, RULES_FILE);
const original = readFileSync(file, "utf8");
const { manifest } = loadRepo(root);
let bad = 0;
try {
  for (const e of manifest) {
    writeFileSync(file, withoutRule(original, e.rule));
    const r = spawnSync("npx", ["vitest", "run", e.test], { cwd: root, encoding: "utf8" });
    writeFileSync(file, original);
    if (r.status === 0) { console.error(`::error::${e.id}: ${e.test} still passes with the rule removed, so it does not prove the rule (TC-7.5)`); bad = 1; }
    else console.log(`${e.id}: ${e.test} fails without the rule`);
  }
} finally { writeFileSync(file, original); }
process.exit(bad);

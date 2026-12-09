/**
 * ORW-241 (27a): one startup line saying whether the engine's two secrets are set, so the journal on each host shows its posture
 * before orwell-update.sh starts minting a missing ORWELL_ENGINE_TOKEN. Presence only: no value, length, prefix or hash is ever
 * logged (an empty string counts as absent, as the engine itself reads it).
 */
export function tokenPostureLine(token: string | undefined, adminToken: string | undefined): string {
  const state = (v: string | undefined): string => (v ? "present" : "absent");
  return `[orwell] engine token: ${state(token)}; admin token: ${state(adminToken)}`;
}

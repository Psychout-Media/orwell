import { describe, it, expect } from "vitest";
import { GameSessionRegistry } from "../../src/composition/registry";
import { resolvePending } from "../../features/support/answerPending";
import { npc } from "../../src/domain/ids";

/**
 * ORW-1304 (TC-4.5): no houseguest is ever handed a secret they do not know, or one that is sealed. A played-season sweep over the inputs the narrator voices a houseguest from:
 * each houseguest's voice view (`npcVoice`, what they know and may say) and the moment prompt (the world block, the Show Brief). Each houseguest is told ONE unique secret (a witnessed pathway); the player has a Diary Room
 * entry (sealed from the whole house) and the Vault holds a confessional. The game is then played turn after turn. At every turn:
 *  - a houseguest's voice view carries no secret that the engine's own knowledge service does not list as known to THEM (a secret that travelled by gossip is theirs once the pathway landed);
 *  - no voice view, and no moment prompt, carries the Diary Room entry or the Vault confessional, ever.
 * Roles only; the tokens are made-up sentinels.
 */
const step = (s: any) => { const v = s.advanceGame(); if (v.pending) resolvePending(v.pending, (req: any) => void s.submitDecision(req)); };

describe("ORW-1304 played: what the narrator voices a houseguest from holds only what that houseguest knows", () => {
  it("no houseguest is handed another's secret without a pathway, and nobody is handed a sealed one, over a played stretch", () => {
    for (const seed of [4, 9]) {
      const reg = new GameSessionRegistry();
      const sb = reg.sandboxFor(`orw1304-${seed}`);
      const s = sb.session as any;
      s.setPremiereEntrancesEnabled(true);
      s.setBedRushEnabled(false);
      s.createCharacter({ playerName: "P", seed });
      s.live.playedGame = true;
      const ids: string[] = s.house.npcs.map((n: any) => n.id);
      const secret = (id: string) => `SECRET_SENTINEL_1304_${seed}_${id.replace(":", "_")}_TOKEN`;
      const DIARY = `DIARY_SENTINEL_1304_${seed}_TOKEN`;
      const VAULTED = `VAULT_SENTINEL_1304_${seed}_TOKEN`;
      for (const id of ids) sb.engine.knowledge.seedBelief(id as never, { content: secret(id), factId: `orw1304:${seed}:${id}` }, "witnessed");
      sb.engine.knowledge.recordDiaryRoom(DIARY);
      sb.engine.vault.writeHidden({ id: `orw1304:v:${seed}`, kind: "confessional", content: VAULTED });
      s.noteMessage({ messageId: "m0" });
      // NOTE: in a played game the voice view's `knows` is the disclosure-gated set (a told secret is NOT listed until the houseguest decides to share it), so a told secret is absent from the view here: the sweep guards the wall, not the positive path
      let checked = 0;
      for (let t = 0; t < 30; t++) {
        step(s);
        if (t % 3 === 0) s.noteMessage({ messageId: `m${t + 1}` });
        const prompt = JSON.stringify(s.getMomentPrompt({ brief: {} as never }));
        // by design the narrator is told the PLAYER's own Diary Room (with 'NEVER voice it to a houseguest'); it may sit only in that one labelled block, never in the world block or a houseguest line
        for (let at = prompt.indexOf(DIARY); at !== -1; at = prompt.indexOf(DIARY, at + 1)) expect(prompt.slice(Math.max(0, at - 700), at), `seed ${seed} turn ${t}: the Diary Room entry sits outside its own block`).toContain("THE PLAYER'S DIARY ROOM");
        expect(prompt, `seed ${seed} turn ${t}: the moment prompt carries the Vault confessional`).not.toContain(VAULTED);
        for (const id of ids) {
          const voice = s.npcVoice(npc(Number(id.split(":")[1])) as never) ?? s.npcVoice(id as never);
          if (!voice) continue;
          const blob = JSON.stringify(voice);
          checked++;
          expect(blob, `seed ${seed} turn ${t}: ${id}'s voice view carries the Diary Room entry`).not.toContain(DIARY);
          expect(blob, `seed ${seed} turn ${t}: ${id}'s voice view carries the Vault confessional`).not.toContain(VAULTED);
          const knownToThem = new Set(sb.engine.knowledge.knownTo(id as never).map((f: any) => f.content as string));
          for (const other of ids) {
            if (other === id || !blob.includes(secret(other))) continue;
            expect(knownToThem.has(secret(other)), `seed ${seed} turn ${t}: ${id}'s voice view holds ${other}'s secret without the engine listing it as known to ${id}`).toBe(true);
          }
        }
      }
      expect(checked, "the sweep read real voice views").toBeGreaterThan(100);
    }
  }, 120_000);
});

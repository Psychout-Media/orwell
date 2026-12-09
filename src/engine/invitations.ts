/**
 * ORW-1313 (TC-5.3 acceptance 4): a houseguest who tells the player where to find them ("I'll be up in the HOH room, come find me") keeps to it for a few game hours. Pure constant; the stand lives on
 * the live season (`appointments`) beside the open-ledger entry that recorded the words, and the adapter's `invitationSweep` does the walking. Engine-only, played games only.
 */
export const APPOINTMENT_HOURS = 4;

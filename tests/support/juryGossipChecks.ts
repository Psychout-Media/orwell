import type { KnowledgeFact } from "../../src/domain/knowledge";
import { isSealedAttribution } from "../../src/engine/heldFacts";

/**
 * Review of #4335: whether the TELLER's own copy of a fact is a sealed ballot attribution (the jury-house blame pathway or the traitors'-fury blame lineage). The listener's copy always reads
 * `told-by:<teller>`, so the check must be made where a sealed attribution would sit: on the teller.
 */
export const tellerHoldsItSealed = (tellerKnows: readonly KnowledgeFact[], factId: string): boolean =>
  tellerKnows.some((g) => g.factId === factId && isSealedAttribution(g)); // the one sealed-ballot rule, shared with production

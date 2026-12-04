// Wire shapes. Only the fields the new front end reads; see docs/design/fe-api-contract.md.

export interface HistoryRow {
  role: string;
  id?: string;
  seq?: number;
  content: string | Array<{ type: string; text?: string }>;
  metadata?: {
    _db_id?: string;
    _seq?: number;
    client_msg_id?: string;
    timestamp?: string;
    game_moment?: string;
    thinking?: string;
    [k: string]: unknown;
  };
}

export interface NamedRef {
  id: string;
  name: string;
}

export interface RosterEntry {
  id: string;
  name: string;
  status: string;
  isPlayer?: boolean;
  portrait?: string | null;
}

export interface PendingOption {
  id: string;
  name?: string;
}

export interface Pending {
  kind: string;
  prompt?: string;
  /** A ceremony watch step's one line (ORW-281 4b). */
  text?: string;
  juror?: NamedRef;
  ceremony?: { kind?: string; step?: number; of?: number };
  options?: PendingOption[];
  pick?: number;
  binding?: boolean;
  appeals?: string[];
  stillIn?: NamedRef[];
  round?: number;
  evictee?: NamedRef;
  finalist?: NamedRef;
  offer?: { from?: NamedRef; kind?: string; terms?: string };
  /** Informed-jury brief: what each finalist's jurors said. */
  jurorBrief?: Array<{ finalist?: NamedRef; heard?: string[] }>;
}

/** GET /api/orwell/status (`_BROWSER_STATUS_SHAPE`, ORW-768): the HUD, the season bar and the decision card. */
export interface GameStatus {
  started?: boolean;
  beatSeq?: number;
  week?: number;
  phase?: string;
  timeOfDay?: string;
  earlyMorning?: boolean;
  dayNumber?: number;
  finished?: boolean;
  winner?: NamedRef | null;
  lastEviction?: { evictee?: NamedRef | null } | null;
  hoh?: NamedRef | null;
  nominees?: NamedRef[];
  veto?: { holder?: NamedRef | null; used?: boolean; players?: NamedRef[] } | null;
  pending?: Pending | null;
  castingHouse?: { state?: string; authored?: number; total?: number; missing?: number } | null;
}

/** GET /api/orwell/whereabouts (`_BROWSER_WHEREABOUTS_SHAPE`): the room strip and presence. */
export interface Whereabouts {
  room?: string;
  roomNames?: Record<string, string>;
  zone?: string;
  present?: Array<{ id: string; name: string; tell?: string }>;
  nearby?: Array<{ room: string; present: NamedRef[] }>;
  tracked?: Array<{ id: string; name: string; room: string; stale?: boolean }>;
  conspicuous?: string[];
  privateTalk?: { with?: NamedRef | null } | null;
}

/** GET /api/orwell/state (`_BROWSER_STATE_SHAPE`, ORW-707): the cast wall and the player. No whereabouts, no pending. */
export interface GameState {
  started: boolean;
  beatSeq?: number;
  house?: Array<{ id: string; name: string; status: string }>;
  player?: { id: string; name: string; status?: string };
}

/** One `chat` event body: the unchanged chat_stream payload (`d` of an `event` frame; ws_routes `_sse_to_payload`). */
export interface StreamEvent {
  /** `data: [DONE]` arrives as `{done: true, runId}`. */
  done?: boolean;
  /** An SSE `event: error` is tagged `event: "error"`. */
  event?: string;
  terminal?: boolean;
  reason?: string;
  message?: string;
  beat?: string;
  redo?: number;
  fallback?: boolean;
  type?: string;
  delta?: string;
  thinking?: boolean;
  id?: string;
  seq?: number;
  clientMsgId?: string;
  role?: string;
  content?: string;
  ts?: string;
  moment?: string;
  runId?: string;
  name?: string;
  stage?: string;
  tool?: string;
  pending?: Pending | null;
  status?: number;
  text?: string;
  error?: string | { message?: string };
}

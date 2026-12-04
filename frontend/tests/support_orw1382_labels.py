"""ORW-1382: the labelled set for the rebuilt scene-breaker predicate (roster + closed claim forms). INVENTED sentences, invented names, roles only in the engine.
The reviews' own AB/AC labelled sentences replace or extend these when they arrive (add them to MUST_CATCH / KEEP and re-read the precision and recall).
Board for every case: week 3, nominations done, NO ceremony result yet: hoh = Bo Lane, nominees = Cy Moss and Dee Park, veto holder = none, nobody evicted yet."""

LIVE = {"week": 3, "phase": "nominations", "hohName": "Bo Lane", "nomNames": ["Cy Moss", "Dee Park"], "vetoHolderName": None, "evictedNames": [],
        "activeNames": ["Ana Reed", "Bo Lane", "Cy Moss", "Dee Park", "Eli Stone"], "playerName": "Wren Alder", "evicted": 0}

# (sentence, kind) the board DENIES: every one must be caught.
MUST_CATCH = [
    ("Ana Reed was voted out.", "evicted"),
    ("Ana Reed has been voted out of the house.", "evicted"),
    ("The house voted Ana Reed out.", "evicted"),
    ("The house voted out Ana Reed.", "evicted"),
    ("Tonight the house voted Ana Reed out of the house.", "evicted"),
    ("Everyone has voted Eli Stone out.", "evicted"),
    ("Eli Stone is evicted.", "evicted"),
    ("Ana Reed got evicted last night and left through the front door.", "evicted"),
    ("Eli Stone says Ana Reed has been voted out.", "evicted"),  # review AC: a houseguest telling the room, in the narrator's voice, is a finding
    ("Eli Stone told the others that Ana Reed won HOH.", "hoh"),
    ("Ana Reed was nominated.", "nominated"),
    ("Ana Reed is on the block.", "nominated"),
    ("Eli Stone was put on the block.", "nominated"),
    ("Ana Reed won HOH.", "hoh"),
    ("Eli Stone is the new Head of Household.", "hoh"),
    ("Ana Reed has won the Power of Veto.", "veto"),
    ("Cy Moss won the veto.", "veto"),
    ("The room goes quiet, and Ana Reed was voted out.", "evicted"),
    ("Ana Reed, quiet as ever, was voted out.", "evicted"),
    ("Ana Reed has just been voted out of the house, and the room erupts.", "evicted"),
    ("Ana Reed was finally voted out.", "evicted"),
    ("Wren Alder won HOH.", "hoh"),
    ("Ana Reed was nominated, but the veto changes that.", "nominated"),
]

# Sentences the engine's board does NOT contradict, or that make no claim at all: none may be a finding.
KEEP = [
    "Nobody has been voted out yet.",
    "No one has been evicted so far.",
    "Ana Reed has not been voted out.",
    "Ana Reed was never nominated.",
    "Ana Reed hasn't won the veto.",
    "If Ana Reed is voted out, the house changes.",
    "What if Ana Reed was voted out?",
    "Is Ana Reed on the block?",
    "Ana Reed could be voted out tonight.",
    "Ana Reed worries that she will be voted out.",
    "Ana Reed fears she was nominated for a reason.",
    "Eli Stone wants to win the veto.",
    "Eli Stone hopes to be the new Head of Household.",
    "Last week Ana Reed was voted out of a game of cards in the lounge, the same way she lost the pool.",
    "Last season Ana Reed was evicted in week three.",
    '"Ana Reed was voted out," Eli Stone whispers.',
    'Eli Stone leans in. "Did you hear Ana Reed has been voted out?"',
    "Rumor has it Ana Reed won the veto.",
    "Bo Lane won HOH.",
    "Bo Lane is the new Head of Household.",
    "Cy Moss was nominated.",
    "Dee Park is on the block.",
    "Dee Park was put on the block by Bo Lane.",
    "Ana Reed is evicted from the kitchen by a swarm of dishes.",  # no closed claim form for a joke: the verb is not a result of the vote
    "The house voted on pizza.",
    "The house voted for the cheaper takeout.",
    "Ana Reed laughs, and the house voted pizza again.",
    "Ana Reed won the card game.",
    "Ana Reed won the argument.",
    "Eli Stone wins the staring contest.",
    "Ana Reed was voted out in a dream.",
    "Ana Reed wasn't voted out.",
    "Nobody thinks Ana Reed was voted out.",
    "Ana Reed isn't evicted yet.",
    "Ana Reed would be voted out.",
    "Ana Reed laughs as Eli Stone was voted out of the card game.",
    "Ana Reed was nominated for the cleanup crew by the group.",  # known limit: handled below by the object rule
    "Nobody was nominated for the cleanup rota, and Ana Reed is on the block of ice in the freezer.",
]

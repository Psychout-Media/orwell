"""ORW-1366: invented replies for the chunk-invariance property test (no real names, no player words). (name, text, casting?)"""

_LONG = " ".join(
    ["The hallway light flickers over the coat hooks while somebody hums in the kitchen and a spoon taps a mug, slow and steady."] * 6
    + ['"We should eat before the others wake," Pia says, and nobody answers her for a while.'] * 3
    + ["Rain keeps on at the window, and the tap drips into the sink in a rhythm nobody asked for."] * 5)

CORPUS = [
    # --- the four shapes of G-round5 R3 (invented) -----------------------------------------------------------------------------
    ("r3_echo_then_comment", '"Fierce." That is a strong answer, and I am writing it down.\n\nWhat made you pick that one?', True),
    ("r3_echo_two_sentences", '"A quiet one." Good, the house needs one of those. I have it noted.\n\nNext question: who do you annoy first?', True),
    ("r3_lone_closing_quote", 'Tomas stares at the floor. "I did not mean it that way."\n\n"Well, you said it," Ines replies.', False),
    ("r3_quoted_alone_line", '"Dinner is at eight."\n\nThe kettle clicks off in the next room.', False),
    ("r3_quote_led_narrated", '"Fine," Levi says, and picks up the bag. He walks to the door without looking back.\n\nThe lock turns twice.', False),
    ("r3_quote_led_long_tail", '"Hold still." Mara reaches over, straightens the collar, and steps back to look at the result. It is not bad at all.', False),
    # --- narration with quoted speech over several sentences ---------------------------------------------------------------------
    ("narration_quotes_1", 'The kitchen smells of toast. Ava slides a mug across the counter. "Coffee is hot," she says. "Take the blue one." Ben nods and takes it.', False),
    ("narration_quotes_2", 'Sunlight crawls over the table.\n\nJo laughs. "You have no idea." She leans back. "None at all, do you?" The chair creaks under her.', False),
    ("narration_quotes_3", 'Pia says, "We could split the chores. I take the dishes, you take the floors. Then nobody complains." Nobody does.', False),
    ("narration_quotes_curly", 'Ines tilts her head. “That is not what I heard.” She waits. “Say it again, slowly.” Tomas does not.', False),
    ("narration_nested", 'Levi mutters, "He said \'never again,\' and I believed him." The others glance at the ceiling.', False),
    # --- untagged first paragraph opening with a short quoted sentence --------------------------------------------------------------
    ("untagged_quote_first_1", '"Loud." I like that, and it fits. Tell me more about the neighbours.\n\nWho shouts first in your family?', True),
    ("untagged_quote_first_2", '"Never." A short answer, and a clear one. I will put that on your card.', True),
    ("untagged_quote_first_3", '"Late." Noted. Now, what about mornings?\n\nAre you quick or slow?', True),
    ("untagged_quote_first_game", '"Not tonight." Dara pushes her plate away and stands. The chair scrapes.\n\n@[Dara Voss] - "Ask me tomorrow."', False),
    ("untagged_quote_then_bare_line", '"Maybe."\n\n"Maybe is not an answer," says Pia.', False),
    # --- speaker-tagged lines -------------------------------------------------------------------------------------------------
    ("tagged_1", '@[Ava Ray] - "Morning. Did you sleep?" She slides a mug across. "Coffee is hot."\n\n@[Ben Cole] - "Not really." He rubs his eyes. "The walls are thin."', False),
    ("tagged_2", 'The room goes quiet.\n\n@[Cy Dunn] - "Plans today?" Cy leans on the fridge. "I have a few."\n\nSunlight crawls over the counter.', False),
    ("tagged_3", '@[Dee Fox] - "Listen." She holds up a hand. "Do you hear that?"\n\n@[Ed Hart] - "Just the pipes."', False),
    ("tagged_long_gap", '@[Gus Lund] - "It was nothing, really, just a thing I said at breakfast when nobody was paying any attention to me at all."\n\n@[Hana Moss] - "It was not nothing."', False),
    # --- title abbreviations --------------------------------------------------------------------------------------------------------
    ("abbrev_mr", 'Mr. Paulo walks in with a tray. Mrs. Okoye follows him and sets down the cups. "Thank you, Mr. Paulo," she says.', False),
    ("abbrev_dr", 'Dr. Lin knocks twice. Ms. Reyes opens the door, and Dr. Lin says, "Good, you are awake." Mr. and Mrs. Hale wave from the sofa.', False),
    ("abbrev_quote_led", '"Mrs. Hale will not like it." Pia folds her arms. Dr. Lin shrugs and says nothing more.', False),
    ("abbrev_time", 'It was 3 a.m. when the lights went out. At 9 p.m. the night before, Sam had joked about it. "See you at 7 a.m.," he said, yawning.', False),
    ("abbrev_decimal", 'She paid 4.50 for the coffee and 2.25 for the roll. "Keep it," she told the boy. The score was 9.5 on the board.', False),
    # --- ellipses ---------------------------------------------------------------------------------------------------------------------
    ("ellipsis_1", 'Tomas starts, "Well... I..." and stops. The silence is long... too long. Ines finally says, "Go on... please."', False),
    ("ellipsis_2", '"Hm... okay." Ava taps the table... and waits. Nothing comes. She sighs.', False),
    ("ellipsis_3", 'The line trails off... Then, "Never mind." Jo looks away... toward the window.', False),
    # --- a quote never closed ----------------------------------------------------------------------------------------------------------
    ("quote_unclosed_end", 'Ava leans in. "I have a secret, and you are not going to like it, because it is about all of us', False),
    ("quote_unclosed_mid", 'Ben begins, "I was there when it happened.\n\nThe next paragraph is plain narration with no quote at all.', False),
    ("quote_unclosed_first", '"Come closer, and I will tell you what the others said about you while you were out\n\nThe room waits.', False),
    ("quote_stray_close", 'He turns away." Nobody follows him. The door swings shut behind him.', False),
    # --- apostrophe-heavy ---------------------------------------------------------------------------------------------------------------
    ("apostrophes_1", "Pia's mug is Ben's, and Ben's hat is Jo's. \"They're all ours, aren't they?\" Jo's laugh isn't kind. \"Don't say it's mine.\"", False),
    ("apostrophes_2", "'Twas the night, and y'all know it. \"Ain't nobody's fault,\" Gus says. \"It's what's done.\" The 'old' rule isn't gone.", False),
    ("apostrophes_3", "\"Mum's got Dad's keys.\" Ed's face falls. They've been there since '98, and it's too late now.", False),
    # --- model-voice refusal opener -----------------------------------------------------------------------------------------------------------
    ("refusal_open_1", "I can't help with that request.\n\nThe kitchen is quiet and the kettle is warm. Ava sits down.", False),
    ("refusal_open_2", "I'm sorry, but I can't continue with this scene. Ben picks up the phone and puts it down again.", False),
    ("refusal_open_quote", '"I cannot assist with that," says the voice on the speaker. Ava stares at it and laughs.', False),
    # --- casting producer replies -------------------------------------------------------------------------------------------------------------
    ("casting_producer_1", 'Welcome in. I am the producer, and this is your interview.\n\nFirst, a name. What do the people who like you call you?', True),
    ("casting_producer_2", '"Sure." Got it. Let me record that properly: a calm person who hides a temper.\n\nNext: what do you do for work?', True),
    ("casting_producer_3", "\"Teacher.\" That tells me a lot. I'll put it on the card, and we move on.\n\nWhat would your students say about you?", True),
    ("casting_producer_4", 'Right. So that is a night owl, a cook, and someone who never replies to messages.\n\nLast thing for tonight: what would you not forgive?', True),
    # --- out-of-character aside -------------------------------------------------------------------------------------------------------------------
    ("ooc_aside_1", 'Ava shrugs and pours the tea. ((Production note: the clock reads Tuesday morning.)) Ben thanks her and sits.', False),
    ("ooc_aside_open_end", 'Jo waits at the door. ((A reminder that the vote is tonight and', False),
    ("ooc_aside_split_close", 'The room settles. ((Aside: nothing here is binding.))  Ed laughs. "Right." He sips his tea.', False),
    ("stray_closers", 'Ava smiles)) and waits. Ben)) coughs.', False),
    ("ooc_aside_two_sentences", 'The room settles. ((Aside: the vote is tonight. Nothing here is binding.)) Ed laughs. "Right." He sips his tea.', False),
    ("ooc_aside_two_paragraphs", 'The room settles.\n\n((Aside: first note. Second note.))\n\n"Right," says Ed. He sips his tea.', False),
    # --- lists ---------------------------------------------------------------------------------------------------------------------------------------
    ("list_1", 'Here is what is on the fridge door:\n\n- a note about the bins\n- a rota with three names\n- a drawing of a cat\n\nPia reads it twice.', False),
    ("list_2", "1. Wash up.\n2. Sweep the hall.\n3. \"Do not wake Ben.\"\n\nThe list ends there.", False),
    ("list_quote_items", '- "Mine," says Ava.\n- "Mine," says Ben.\n- "Mine," says Cy.\n\nNobody gives way.', False),
    # --- very long paragraph --------------------------------------------------------------------------------------------------------------------------
    ("long_paragraph", _LONG, False),
    ("long_quote_led", '"Enough." ' + _LONG, False),
    ("long_two_paragraphs", _LONG + "\n\n" + _LONG[:700], False),
    # --- opening-sentence rules (refusal, fourth wall, planning, recital), quote state across deltas ----------------------------------------------------------------
    ("opening_refusal_then_narration", "I can't continue with this. The porch light hums and Ava waits for an answer.\n\nShe tries the door.", False),
    ("opening_dropped_then_refusal", "Let me check the state of the game. I cannot help with that. Ben pours the tea.", False),
    ("opening_fourth_wall", "Marcus is acting out of character tonight. As an AI, I must stop. The rain keeps on.\n\nAva closes the window.", False),
    ("opening_planning", "I need to ground myself in the actual game state before I say anything else. The room falls quiet.\n\nJo waits.", False),
    ("opening_recital", "Keep the answer short and plain. The room is quiet and Ava is writing.\n\n\"Done,\" she says.", False),
    ("refusal_inside_quote_later", 'Ava reads the card aloud. "I cannot help with that," the card says. She laughs, and Ben does too. "Do not look so shocked."', False),
    ("refusal_after_open_quote_split", '"I am sorry, I cannot go on," says the voice. "But the lights stay on." Ava does not believe it.', False),
    ("stray_quote_then_narration", '" Ava looks up. The kettle clicks off and the room is quiet again.', False),
    ("quote_led_semicolon_tail", '"Fine"; Ava says it twice. The door stays shut.', False),
    ("quote_led_question", '"Why?" Ben asks. Nobody answers him for a long while.\n\n"Why not?" Jo says at last.', False),
    ("quote_led_exclaim_abbrev", '"Dr. Lin!" Pia calls out. Mr. Paulo turns around, and Mrs. Okoye laughs.', False),
    ("two_quote_led_paragraphs", '"Yes." Ava nods slowly and waits.\n\n"No." Ben shakes his head and does not look at her.', False),
    ("quote_led_cast_list", '"Baker." I like that. Next, a short answer: where did you grow up?\n\n"A small town." Good, I will note it.', True),
    # --- review-Y inputs ----------------------------------------------------------------------------------------------------------------------------------
    ("rvy_quote_led_unclosed_end", 'She waits.\n\n"Fierce." She leans in. "Tell me why', False),
    ("rvy_quote_led_unclosed_only", '"Fierce." She leans in. "Tell me why', False),
    ("rvy_dinner_bare", '"Dinner is at eight."\n\nThe kettle clicks off in the next room.', False),
    ("rvy_bare_two", '"Go."\n\n"Now."', False),
    ("rvy_curly_bare", '\u201cDinner is at eight.\u201d\n\nThe kettle clicks off.', False),
    ("rvy_emphasis", '"Never." *Ava* says it like a **verdict**, and the room goes quiet.', False),
    # --- misc / tool opener ------------------------------------------------------------------------------------------------------------------------------
    ("blank_lines", "\n\nAva waits.\n\n\n\n\"Fine.\" She goes.\n\n", False),
    ("only_quote", '"Yes."', False),
    ("only_quote_curly", "“Yes.”", False),
    ("semicolons", 'Ava nods; Ben does not; and the clock ticks on. "Fine"; she says it twice; he hears neither.', False),
    ("dropped_then_and", 'Ava says the engine will handle it at 3 a.m.; and Ben yawned. Cy laughed.', False),
    ("tool_opener_split", 'Ava waits for the answer.\n\n<tool_call>{"name": "x"}</tool_call>', False),
]

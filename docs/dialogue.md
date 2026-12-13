# Branching dialogue

Open **Scene → Dialogue…** and accept the starter conversation. Press **Play** to board Mira's ferry or stay in the village. Each choice reaches a different ending. **Close** dismisses the final line. Loading the scene starts the conversation again.

Add a line with a unique ID and enter its text. A blank speaker works for narration. Select the opening line, then add up to four choices per line. **Always** follows **Next / true**. To test a condition, declare a Boolean variable such as `ticket` in the scene or global scope. Choose it in **Condition**, set **Next / true** to `island` and **False** to `village`. The game reads the variable when the player clicks.

Use **Get String Variable** in gameplay to read the current line ID. The default variable is `dialogue_line`. Closing the last line preserves its ID for gameplay. Removing a conversation keeps its variable available to existing nodes. Use **Undo** to reverse a dialogue edit and **Save** to persist the project.

Each scene supports one conversation of up to 64 lines. Validation checks both possible Boolean outcomes for missing destinations, unreachable lines and loops without an exit. Each line consumes one UI template from the scene budget of 128. The compiler reserves the widget ID `ne_dialogue` and template IDs `dialogue_<line ID>`. The authored graph stays editable separately.

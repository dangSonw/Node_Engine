# Merge scene and gameplay edits

Run the command from the NodeEngine checkout. Supply three revisions of
the same scene or graph JSON file in common ancestor, local, incoming order.
The first command checks the merge. The second writes a review copy.

```powershell
.\.venv\Scripts\python.exe -m editor.merge base.json ours.json theirs.json --project Game\Game.nen
.\.venv\Scripts\python.exe -m editor.merge base.json ours.json theirs.json --project Game\Game.nen --output merged.json
```

Use `--scene-id garden` to select a scene other than the entry scene.
`--project` checks the result with the companion document and compiles
the project in memory. This supports both `.nen` and legacy `project.json`.
Standalone mode validates a scene, including dialogue routes and condition
variables, or compiles a graph with an empty scene.

## Merge all scenes together

Use three project folders with identical manifest data. Resolve binary edits
in the local folder first. The first command checks every scene and graph.
The second applies the changes to the middle project.

```powershell
.\.venv\Scripts\python.exe -m editor.merge --all-scenes base\Game.nen ours\Game.nen theirs\Game.nen
.\.venv\Scripts\python.exe -m editor.merge --all-scenes base\Game.nen ours\Game.nen theirs\Game.nen --apply
```

The command compiles all merged documents together so a global variable can
change across several scenes in one operation. It checks static asset references
and sprite atlas dimensions against local files. Binary files stay under version
control. A conflict in any document stops the entire merge before saving.
The project save operation checks for concurrent document edits and rolls
back files if a write fails.

## Matching and conflict rules

The merge matches entities, graph nodes, event definitions and dialogue lines
by ID. It also matches scene-level materials, sprites, sprite state machines,
tilemaps, sounds and UI templates by ID. For example, one author can rename a
sprite while another adjusts its width. Merge any referenced files under
`assets/` separately in version control. Two authors can edit different endings
or change the speaker and text of the same line independently. Competing edits
to the same text report its path, such as
`/features/gameplay/dialogue/lines/island/text`. If the combined dialogue traps
players in a loop, validation stops before writing the output.

Built-in execution links follow the source port, and data links follow
the target port.
Links between project-defined nodes use both endpoints. Port metadata
travels with each wire. Concurrent insertions keep each author's relative
order, with local entries first when unconstrained. Other lists, including
choices within one line, cutscene cues, tile arrays, vectors and function definitions,
are merged as a single value.

Exit status 0 means validation succeeded. Status 1 reports the first
conflict with an ID-based path, e.g. `/entities/player/position`.
Status 2 indicates a document, compilation, argument or I/O error.
Resolve the reported change and rerun the command. An existing output
file is replaced atomically after successful validation.

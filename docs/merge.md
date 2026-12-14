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

### Merge changes to the scene list

For three version 2 revisions of the same project, add `--merge-manifest`
to include changes to the manifest. Run the check first.

```powershell
.\.venv\Scripts\python.exe -m editor.merge --all-scenes --merge-manifest base\Game.nen ours\Game.nen theirs\Game.nen
.\.venv\Scripts\python.exe -m editor.merge --all-scenes --merge-manifest base\Game.nen ours\Game.nen theirs\Game.nen --apply
```

Scenes match by ID across revisions, including renamed files. Independent
additions retain the authors' order. A deleted scene conflicts with an edit
to its entry, graph or scene. Removing a scene from the manifest leaves its
files on disk. A new path must be unoccupied. The project ID must agree
across all three manifests. Other lists such as the manifest asset inventory
merge as a single value.

### Resolve referenced asset conflicts

Both forms of `--all-scenes` compare SHA-256 hashes across the three folders
for referenced files, including model dependencies. An incoming change
that differs from the local file stops the merge. The conflict report
lists each path and identifies incoming edits, deletions and divergent
contents. Local-only edits and matching revisions pass automatically.

To accept an incoming edit, resolve the asset in the local folder through
version control and run the check again. To keep the local file, repeat
`--keep-local-asset` for each chosen path exactly as the report prints it.
Review the result and repeat the command with `--apply` to save.

```powershell
.\.venv\Scripts\python.exe -m editor.merge --all-scenes base\Game.nen ours\Game.nen theirs\Game.nen --keep-local-asset assets/tone.wav
```

The command rejects stale or misspelled choices and requires valid local
references. It writes project documents only. During publication it rechecks
the asset hashes in all three folders and rolls back document writes if an
asset changed.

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
document conflict with an ID-based path, e.g. `/entities/player/position`,
or the list of pending asset conflicts.
Status 2 indicates a document, compilation, argument or I/O error.
Resolve the reported change and rerun the command. An existing output
file is replaced atomically after successful validation.

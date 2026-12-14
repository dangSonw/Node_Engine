# Creator Library media packages

Open **Scene → Creator Library…** and select one or more visible rows using
Ctrl or Shift. Choose **Export package…** and save the `.nepack` outside the
project's `assets/` folder. Only visible selected rows are included.

* Select a model or an embedded animation clip to include the entire glTF or
  GLB, its rig, sibling clips, external buffers and local textures.
* Select a sprite to keep its atlas, size, pivot, filter and identifier.
  Selecting a sprite state machine also brings its sprite and frame sequences.
* Vector sprites include the editable `.vector.json` and its PNG. Selecting
  the **Vector Art** file or its PNG alone transfers both files without a
  scene registration. To revise the drawing after import, use **Show in Assets**,
  then right-click either file and choose **Edit Vector Art…**.
* Select a named sound to include its scene registration. Selecting a raw
  image, audio or video file transfers the file for use in the target project.
  Video files are stored as media. Playback depends on the host.

Open the target project and the scene that will own the registrations. Use
**Scene → Creator Library… → Import package…**. The preview lists new paths,
existing files with matching SHA-256, registration IDs and conflicts.
Different content at the same path or a different definition using the same
ID blocks the whole import. Resolve the conflict in the source project and
export again. Repeating a successful import reuses the existing files and IDs.

After confirming, use **Show in Assets** to locate a model. Double-click the
model there to place it. Save the project to persist scene registrations.
Undo removes the newly added registrations together. Copied media stays
available for Redo and for other scenes.

Packages use a version 1 ZIP manifest with relative project paths, one
payload per distinct SHA-256, up to 4,096 files and 1 GiB of unpacked data.
Each new file is verified in a temporary directory before publication.
The importer validates model references and sprite grids. Native playback
and final model compatibility are checked when previewing or running a game.

## Transfer a design with a NodeSCP recipe

Write a UTF-8 file such as `assets/recipes/Beacon.nodescp` in the source
project. Select the recipe **and any media it references** when exporting.
Import copies the file. To build its design in the open scene, select the
imported recipe in Creator Library, choose **Preview recipe…**, enter a
value such as `beacon` for `tag`, review the counts and expanded commands
in the details pane, then choose **Apply**.

```python
vars(${tag}_hp=3)
mesh.box('${tag}',[0,2,0])
mesh.sphere('${tag}_roof',[0,1,0],parent='${tag}')
hud.hearts('hp','${tag}_hp',3,template='${tag}_layout')
${tag}_glow=wave(time(),1)
prefab.capture('${tag}_kit','${tag}','Lantern')
```

This creates an editable hierarchy, a HUD template, a graph expression
and a reusable prefab. Mount the HUD template to display it. Capture runs
after scene creation. Use a different tag to add another copy. Each slot
accepts an identifier matching `[A-Za-z_][A-Za-z_0-9]{0,63}`.

For automation, send these NodeSCP methods with the indicated parameters.
Use the current project revision and copy the fingerprint from the preview.

```json
{"method":"recipe.preview","params":{"revision":"REV","source":"assets/recipes/Beacon.nodescp","ids":{"tag":"beacon"}}}
{"method":"recipe.apply","params":{"revision":"REV","source":"assets/recipes/Beacon.nodescp","ids":{"tag":"beacon"},"fingerprint":"HASH"}}
```

Recipes describe additions explicitly. They accept up to 64 KiB and 512
operations for graph expressions, variables, scene objects, materials,
physics, sprites, sounds, UI and prefab capture. Existing ID conflicts,
changes to existing objects and rewiring existing inputs block the edit.
Changes to the project or expanded recipe require a fresh preview.
One Undo removes the design. Generated asset files stay available for Redo.

## Transfer a complete scene between .nen projects

Save the source and close the destination project before importing. From the
engine checkout, run the first command to preview a transfer. Check the scene
ID, added files and reused paths. Add `--apply` to write it, then reopen the
destination and select the new scene.

```powershell
.\.venv\Scripts\python.exe -m editor.scene_transfer Source\Source.nen Game\Game.nen --scene main --as harbor
.\.venv\Scripts\python.exe -m editor.scene_transfer Source\Source.nen Game\Game.nen --scene main --as harbor --apply
```

To carry a scene to another machine, export it as a standalone project. Use
a fresh folder under an existing directory, then copy that folder as a unit.
Use its manifest as the source for the same import command.

```powershell
.\.venv\Scripts\python.exe -m editor.scene_transfer Game\Game.nen Beacon\Beacon.nen --scene harbor --new --apply
```

The source defaults to its entry scene. The destination keeps its existing
entry scene. The transfer preserves the scene graph, functions, UI layouts,
prefabs and scene-local IDs. Literal Change Scene references back to this
scene follow its new ID. Other literal destinations must already exist.
Resolve dynamic Change Scene inputs before transfer.

The command follows scene asset references, finite Spawn Entity mesh paths,
model dependencies, vector sources and HUD images. Use `--all-assets` to
include every file under `assets/` when computing mesh names at runtime or
using extra files from custom code. Creator Library limits apply to each
transfer (4,096 files and 1 GiB). External development tools, build outputs,
save slots and files outside `assets/` stay in their source location.

Choose a fresh scene ID and unoccupied document paths. The command reuses files
with matching SHA-256 at the same path and reports conflicting paths. It
compiles the combined project before writing, including project type and
global variable checks. After staging, publication writes the manifest last
and rolls back earlier writes on failure. This is an on-disk operation.
Use a project backup or version control to revert a successful import.

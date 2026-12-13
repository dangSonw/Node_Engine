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

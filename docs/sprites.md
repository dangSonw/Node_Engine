# Sprites and frame atlases

The editor and native renderer support PNG/JPEG sprites on a double-sided XY
quad. Each entity has its own frame and X/Y flip state. Entity position,
rotation, scale, hierarchy, visibility and activity apply normally. A sprite
can coexist with a static mesh on the same entity.

## Authoring

1. Open **Scene > Sprites…**, choose **Import Image…**, and select PNG, JPEG or
   static WebP. The editor stores sprites under `assets/sprites` and converts
   WebP to editable PNG for desktop and Android compatibility.
2. Choose **Edit…** to set the grid's columns/rows, world width/height, pivot
   and nearest/linear filter. The grid must divide the image exactly.
3. Select an entity, assign **Sprite** in the Inspector, then choose its frame
   and **Flip X / Flip Y**. Frame numbers start at zero and run left to right,
   then top to bottom. Pivot `[0,0]` is the bottom left; `[0.5,0.5]` is the center.
4. Play, save or build normally. Undo/Redo includes library edits, assignment,
   frame and flips. Undo retains imported image files for Redo.

### Draw a pixel sprite

Open **Scene > Sprites… > Draw Pixel Art…**. Name the sprite and choose a
square canvas of 8, 16, 32 or 64 pixels per side while the canvas is empty.
Pick a swatch or use **Color…** to set color and opacity. Draw with **Pencil**
or drag a **Line**, **Rectangle** or **Ellipse** to preview its outline.
**Fill** changes connected pixels of the same color and alpha within one atlas
frame. **Pick color** samples a pixel and returns to Pencil. Right-drag or
select **Eraser** to restore transparency. Undo and Redo apply to whole
strokes, shapes and fills. History keeps up to 64 actions within a 16 MiB
pixel budget, always retaining the latest action even if it exceeds the budget.

Choose **Add Sprite** to stage the drawing in the library. **Edit…** lets
you configure the atlas before saving. Click **OK** in Sprites to write a
transparent PNG under `assets/sprites` with nearest filtering by default.
Canceling the library discards pending drawings. Assign the new sprite in
the entity Inspector and save the project.

### Draw or revise a layered vector sprite

Right-click the **Assets** list and choose **Draw Vector Art…**, or open
**Inspect assets… > Draw Vector Art…**. Name the sprite and choose a square
PNG size from 128 to 2048 pixels. Drag rectangles, ellipses and freehand
strokes. For a polygon, click its corners and choose **Finish Polygon** or
double-click the last corner. Right-click the canvas to cancel a draft.

Use **Add** for a new layer above the current one. The top row draws last.
Double-click a layer to rename it, toggle its checkbox to show or hide it,
and use **Up** or **Down** to change stacking order. Select a shape from the
list to move it by dragging or adjust its fill, stroke, opacity and width.
Set width to zero for a shape without an outline. Undo and Redo cover the
last 64 drawing and layer edits.

**Add Sprite** writes a transparent PNG and matching `.vector.json` source
under `assets/sprites` and adds a linear-filtered sprite to the current scene.
Assign it in the Inspector and save the project. Right-click either file and
choose **Edit Vector Art…** to edit the original geometry and export again.
Each save creates a fresh file pair so scene Undo and Redo can switch between
revisions. If exactly one sprite uses that PNG in the current scene, edits
retain its ID and atlas settings. Editing a loose source or a PNG shared by
multiple sprite IDs adds a new sprite. Keep the source alongside the PNG to
continue editing layers. The runtime reads the PNG.

### Edit an existing PNG

Select a sprite in **Scene > Sprites…** and choose **Edit Pixels…**. Zoom
and scroll to work on a rectangular image or atlas. Blue lines mark frame
boundaries. Choose **Save Changes** to stage the revision, then **OK** in
Sprites to write a new PNG. Cancel in either dialog discards its pending
edits. The sprite keeps its ID, grid, pivot, dimensions and filter. All
references to that ID in this scene and its prefabs see the revision. Other
sprite IDs sharing the original file keep the old texture. Scene Undo and
Redo switch between the two paths.

Sprites use alpha blending and unlit color by default. Assigning an existing
material overrides color, opacity, alpha mode/cutoff and lighting as it does
for a mesh. Linear filtering clamps samples to each frame's interior to avoid
color bleeding from neighbouring frames. This atlas path does not generate mipmaps.

## Nodes

Rendering IDs **14101–14110** are generated from `nodes/registry.yaml` and call
the same native functions in Preview and exported games.

| Node | Behavior |
|---|---|
| Set Sprite | Assign a registered sprite; reset frame to 0 and clear flips |
| Get Sprite | Return its asset ID, or an empty string if unassigned |
| Clear Sprite | Remove the binding; preserve the entity and its other components |
| Set / Get Sprite Frame | Select/read the zero-based frame |
| Get Sprite Frame Count | Read columns × rows |
| Set Sprite Flip | Set both flip flags without changing transform or pivot |
| Get Sprite Flip X / Y | Read the flip flags |
| Sprite Exists | Check the scene library for an asset ID |

Unknown assets, absent sprite bindings for frame/flip operations, invalid
entities and out-of-range frames report the originating node. Frame setters
reject invalid values before mutation; they do not silently clamp or wrap.

## Persistence and runtime

Scene `sprite_assets` contain version-1 asset definitions: ID/name, relative
texture path, grid, dimensions, pivot and filter. Entity `sprite` values hold
`asset`, `frame`, `flip_x`, `flip_y`, or null. Native Flecs components support
clone, prefab inheritance, explicit overrides, Apply/Reset and snapshots.
Prefab capture stores sprite dependencies; cross-project library import copies
the images and rewrites project-relative paths. Conflicting IDs are rejected.

Images must be inside project assets. Encoded and decoded images are limited
to 64 MiB, with at most 8192 pixels per axis. A library has at most 1024 assets
and an atlas at most 65536 frames. Each distinct sprite image counts once
toward the 256 MiB decoded sprite budget per scene. Sprites, tilemaps and
runtime textures that resolve to the same file share decoded pixels during
that load. Compatible single-level sRGB textures also share GPU storage.
Each material retains its own sampling filter and grid. Reloading reads the
files again. Bad files or grid dimensions abort reload before replacing the
running scene and its GPU resources.

The `scene_loaded` event reports image slots across loaded meshes
(`texture_bindings`), distinct GPU textures (`unique_textures`) and the total
bytes of base-level pixels uploaded once per texture (`texture_upload_bytes`).
Generated mipmaps and driver allocations consume additional GPU memory.

## Android sprite export

**Build Android Game APK** supports universal, ARM64 and x86-64 builds.
By default Android game builds compress native libraries in the APK. Android
extracts them once during installation, which trades extra installed storage
for a smaller download. For direct loading from the APK, clear **Compress
native libraries in the APK** or pass `--direct-native-libs`. Both options
use the same compiled libraries and game artwork. The build log reports the
compressed sizes of libraries, game data and the complete APK.

To reduce the asset archive, enable WebP compression or run
`python -m editor.android_build project.nen --abi arm64-v8a --webp-quality 92`.
Level 100 selects lossless WebP. Lower levels can change colors and alpha.
Only the staged Android copy of eligible PNG sprites changes. The exporter
keeps small files, shared textures, nearest-filtered sprites, atlases and
any PNG whose WebP would be larger. Encoded images are cached between builds.
Android decodes each image into RGBA pixels when loading the scene.
GPU memory still depends on texture dimensions and mipmaps.

## Example and evidence

Open `examples/sprite_demo/project.json`. Space advances the top-left sprite
and wraps after four frames; X/Y toggle flips. Its graph uses the existing
integer/branch/input nodes. The other sprites demonstrate shared-image,
independent-frame rendering. `tools/create_sprite_demo.py` recreates the example.

`tests/test_sprites.py`, `tests/test_sprite_gpu.py` and
`tools/verify_sprite_workflow.py` cover authoring, pixels, native execution,
prefab portability, failed reload and a relocated native build. Current results
are recorded in [validation-report.md](validation-report.md).

Sprite animation clips/state machines, arbitrary atlas rectangles, nine-slice
UI, sprite sorting layers, runtime image-file loading and texture slot overrides
remain pending. Transparent primitives currently sort by center depth; this
does not solve intersecting transparent surfaces. The broader engine goal remains active.

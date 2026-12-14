# NodeEngine 2.0.0

14 December 2026 · [Source tag](https://github.com/dangSonw/Node_Engine/tree/v2.0.0) · [Windows build instructions](getting-started.md#run-200-from-source) · [Previous version](release-1.8.2.md)

Version 2.0.0 groups related nodes by operation, adds a layer view for 2D projects and lets NodeSCP replay an edit before it reaches the canvas. The editor, NodeSCP client and native preview should come from the same checkout. Use `describe` to see the operations available in the connected editor.

**Before you save an older project**, make a copy if you also need to open it in 1.x. Saving a `.nen` file in 2.0.0 raises `minimum_version` to 2.0.0. The editor reads earlier manifests and legacy `project.json` projects. [Project format](project-format.md)

| 2D flight over a mountain lake | 3D flight along a river |
| --- | --- |
| [![Glider, collectible and three-heart HUD](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@8618b75c4f8d5fc456810b3fe516e67f3c528bb0/docs/images/release-2.0.0/flight-2d.png)](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@8618b75c4f8d5fc456810b3fe516e67f3c528bb0/docs/images/release-2.0.0/flight-2d.png) | [![Aeroplane, water and on-screen steering controls](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@8618b75c4f8d5fc456810b3fe516e67f3c528bb0/docs/images/release-2.0.0/flight-3d.png)](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@8618b75c4f8d5fc456810b3fe516e67f3c528bb0/docs/images/release-2.0.0/flight-3d.png) |

Both captures come from the Windows native player at 960 × 540. The flight scenes illustrate the HUD and materials. For an editable scene you can build from this checkout, try [Headland](nodescp-scene.md#rebuild-headland).

## Open a project and frame the scene

**Open Project** accepts a `.nen` manifest, a project directory with a unique manifest, a copied Windows path or a local file URL. The file picker also offers legacy `project.json` projects.

2D editing opens in **2D Layer View** to show sprite planes at their actual depths. Use **2D scene view (XY)** for alignment. 3D editing opens in orbit view. Press **F5** to play through the game camera. In **Inspect running scene**, switch to **Game Camera** to see the HUD. **Shift+F5** returns to editing. [Camera controls](camera.md)

## Try a graph before creating editor nodes

The [generated reference](node-reference.md) lists 1,213 built-in definitions.
On a fresh main graph, `nodes.search` exposes 1,211 of them. Function Input and
Function Output belong to function graphs. A project can add its own types.

The Node Library groups the main graph into 222 entries with all workflows enabled.
The 2D filter offers 212 entries and the 3D filter offers 217 on a fresh graph. Search a concrete
name or use **Mode** in the Inspector to switch operation. Variable nodes have
scope, container and type selectors. **Graph → Clean Up Graph…** previews unused
data nodes, duplicate expressions and constants that can move into input fields.
Apply the cleanup as one undoable change. Repeated anonymous clock and variable readers can share a node. Each consumer still reads its value at execution time.

Enable NodeSCP in **Settings → Plugins**. Run `python -m editor.nodescp --list`, identify the project by path and run `python -m editor.nodescp SESSION --stream`. On a blank game with a free Start output, send these requests one line at a time. Check the returned variables before the last request.

~~~json
{"method":"project.read","params":{"section":"graph"}}
{"replay":120,"graph":"start>>sets(score=0,lives=3)"}
{"apply":true}
~~~

Draft replay runs the main graph in a temporary native preview. The final request applies the immediately preceding successful draft as one undoable edit. Run `project.validate` and save with the revision returned by Apply. After a failed request, read the project again.

- Use node names, numeric IDs or aliases. Combine sources such as a key and a HUD click, initialize multiple numeric variables with `sets`, and express conditions with `and`, `or` and `not`.
- Search with `{"find":"RAPIER.World.castRay"}` or a Three.js or Blender MCP name. Results include argument order, examples, units and known limitations. In a mixed draft use `hud.button('go','Play')>>sets(score=0)` to create an editable control and click handler together.
- Import models, sprites and sounds together with [assets.kit](nodescp-assets.md). Add [12 mesh primitives](nodescp-scene.md#one-command-per-object), inline colors, matching sphere and capsule bodies, seeded terrain, heightmaps, scattered props and layered images with `parallax.stack`.
- Mix scene operations and graph text in an edit batch. Define reusable expressions and action sequences with [short functions](nodescp.md#reuse-a-short-function). Use `atmosphere.set` for presets, fog and day length and `weather.set` for weather and local zones.
- Use `body.weld` for compound props, set density and surface properties, and tune particle bursts, acceleration, lifetime curves and a floor bounce. [Scene recipes](nodescp-scene.md)
- Import a numeric JavaScript or Python formula through **Graph → Import Script Library…**. The editor translates supported expressions into editable scene functions. Use **Compact and Save…** in the function editor to review eligible combinations involving waves, number formatting and widget states. [Formula syntax and limits](functions.md)

## Build a HUD and animate the scene

- Use **Scene → UI Templates… → Native game HUD** for bars, hearts, counters, clocks, icon buttons, text buttons, labels, text fields and checkboxes. Use `hud.patch` and `hud.remove` for focused edits. [Replay a tap in portrait and landscape](nodescp.md#test-a-control-at-two-screen-sizes).
- Create [hinge and slider joints](nodescp-scene.md) and spatialize voices with `audio.spatial`. Check each feature in a paired replay across a save and restart.
- Add a [timeline checkpoint](camera.md#resume-at-a-checkpoint) and restore the pending cues on startup. Use `particles.put` with a sprite sheet, grid, frame rate and radial force field to animate a single emitter.
- Use [local library search](nodescp-assets.md), [scene commands](nodescp-scene.md), [static geometry](nodescp-shapes.md) and [animation and sound](nodescp-motion.md) in a single batch. [Creator Library](creator-library.md) can carry parameterized designs between projects.
- Pause and call `preview.views` to inspect game, layer and orbit views at a single simulation tick. Inspect the returned control rectangles before editing. [Replay worker](replay-worker.md) describes state isolation and process lifetime.
- Bind text, values, visibility, enabled state and checkboxes to compatible scene variables through **Scene → UI Templates…**. Create scene HUDs on **On Scene Loaded** so they reappear after reload. Use a normalized value for health or course progress. Use **Tween Phase** and **Tween Widget** to coordinate a panel with a model or sprite. [Native HUD example](ui.md#show-health-progress-and-an-icon)
- Import static WebP artwork as editable PNG sprites. Use sprite lighting and wave controls for depth and motion. [Sprites](sprites.md)
- Preview **Drifting fog** and **Water reflection** in **Surface Shader Graph…**. Set a detail image, scroll or distort UVs, mask alpha and scope the graph to a shared material. Reuse JSON presets and verify scene lighting in Game Preview. The reflection preset samples an authored image. [Surface shader graph](materials.md#surface-shader-graph)

## Edit and move assets

- Edit static UVs with **Apply UV** or [mesh.uv](nodescp-shapes.md#adjust-texture-placement). Rebuild a Boolean result from its saved operand IDs.
- Use [Reverse Last Move…](persistence.md) in the Asset Inspector to restore a moved model and affected references in the current window. Transfer a scene between projects with [editor.scene_transfer](creator-library.md). Review the plan before adding `--apply`.
- Inspect the [audio waveform and subtitles](audio.md), seek during playback and export a UTF-8 SRT copy. Subtitle editing belongs to the media preview.
- [Project merge](merge.md) checks binary asset conflicts and supports explicit local asset choices.

## Compile, debug and package

- The project compiler caches graph and function lowering locally and rechecks variable dependencies. Desktop C++ export separates generated translation units and preserves timestamps for identical files so incremental builds can reuse object files.
- Eligible numeric loops can execute in batches. The ordinary path handles unsupported bodies and debug stepping. Check behavior with breakpoints and replay when changing a hot loop. Windows playback also compensates for late wakeups in the frame limiter.
- **Build Android Game APK** offers universal, ARM64 and x86-64 targets. Native libraries are compressed by default and extracted at install time. Choose direct loading to avoid that extraction. Optional WebP staging handles eligible PNG sprites. Quality 100 selects lossless encoding. Check the build log for library, game data and APK sizes, and check installed storage on the device. [Android sprite export](sprites.md#android-sprite-export)

## Verification and platform coverage

The Windows release build linked the native preview and standalone game targets. After the version change, 115 tests passed across project loading, version migration, graph editing, node modes, NodeSCP, script import, HUDs, incremental compilation, Android sprite staging and installer archive reuse.

Before tagging, the clean-native development run reported 2,025 passes, two failures and two skips. A fresh process ran 226 tests covering the two failures and changes made during the run. All 226 passed. Matching test IDs against a fresh collection accounted for 2,076 passes and two Windows symbolic-link skips across 2,078 distinct cases. The counts overlap.

The 2D and 3D flight examples passed 32 replay checks. Their frame 635 RGB images matched the captures before graph cleanup. The Headland recipe was applied, undone, redone, saved and reopened in 2.0.0. The scene matched the original document.

Native Android ARM64 debug packages passed signature, alignment and archive integrity checks. Device installation, signed upgrades, prolonged WebView use, battery and thermal measurements remain open. The [verification tracker](https://github.com/dangSonw/Node_Engine/issues/45) also covers Windows installer recovery, physical input, a second GPU and two-host LAN tests.

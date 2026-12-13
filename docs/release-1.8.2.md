# NodeEngine 1.8.2

The [v1.8.2 source tag](https://github.com/dangSonw/Node_Engine/tree/v1.8.2) adds tools for making art, animating characters, building branching stories and recording gameplay. The [1.7.0 downloads](release-1.7.0.md#windows-downloads) belong to the earlier Windows build.

## Opening a project

Open an existing project in the new editor or start with a copy if you also use 1.7.0. Saving a `.nen` project in 1.8.2 raises its minimum engine version to 1.8.2. Use **Save Progress** for values that should survive content updates. **Save Game** captures a running world and checks the program and asset identity when loading it. [Project format](project-format.md) · [Progress and checkpoints](persistence.md)

The Asset Browser can reimport, move and relink glTF and GLB models. Inspect Assets shows which source meshes use each LOD variant. Review the affected references before moving a model, especially paths assembled during play. [Model recovery](persistence.md) · [Texture loading](textures.md)

## Create a playable chapter

1. Draw pixels directly in a sprite or atlas, or combine vector shapes and freehand strokes in layers. Keep the editable vector source beside the exported PNG. For 3D props, edit a procedural profile or move vertices, edges and faces on a static mesh copy. [Sprites](sprites.md) · [Mesh editing](mesh-editing.md)
2. Edit translation, rotation and scale keys on a model. Choose step, linear or cubic interpolation, adjust tangents and add timed notifications. Save a copy to keep the original clip available. [Animation](animation.md)
3. Open **Scene → Cutscene Timeline** to sequence camera cuts, clips, sounds and gameplay events. Scrub the muted draft to check poses. Press **F5** to hear cues and test choices in **Scene → Dialogue**. [Timeline](camera.md#cutscene-timeline) · [Branching dialogue](dialogue.md)
4. Use **Creator Library** to move models, sprites and sounds between projects in a `.nepack` file. Check the import preview for path and identifier conflicts. [Package contents](creator-library.md)
5. Use `python -m tools.record_game` with a saved project and FFmpeg to encode a replay at 60 FPS with 48 kHz stereo audio. NodeSCP can preview edits, author assets and chapters, and replay a game with saved progress. [Recording](recording.md) · [NodeSCP](nodescp.md)

## Weather, movement and rendering

- Choose drizzle, rain, storm, snow, blizzard, dust or fog. Bind intensity to a graph variable. Up to eight overlapping surface zones can dry at different rates under the same precipitation. Give a roof a matching collider to shelter physics contacts. [Weather and particle presets](weather.md)
- Set friction and restitution with a physical material preset or tune the values directly. Contact pairs can select different sounds while a surface is wet. [Physical materials](physics.md#physical-materials) · [Contact sounds](audio.md#contact-sounds)
- Set an active light limit between 1 and 32, inspect excluded lights and choose temporal anti-aliasing with FXAA fallback. The renderer supports GPU skinning with a CPU fallback and can prefetch meshes and reuse shared textures across world cells. [Rendering and streaming](feature-pipeline.md) · [Animation playback](animation.md)
- Willowmere keeps a margin between LOD switches and lets the player slide along obstacles. Use the in-game graphics panel to compare settings. [Willowmere controls](../examples/Willowmere/README.md)

## Builds, apps and collaboration

The engine build reuses configuration and generated files. Build Game stages changed assets. Portable APK builds can reuse Java and DEX output after web edits, and native Android games retain build outputs per ABI. The Live App Designer applies compatible changes to the running page. Local native tests share a build per worker. [Live App](live-app.md) · [App export](app-layouts.md) · [Build and test commands](../DEVELOPMENT.md#incremental-checks)

The native player supports small multiplayer sessions on a trusted LAN. For collaboration, `python -m editor.merge --all-scenes` checks scene and graph changes together before applying them. The three manifests must agree and binary asset conflicts require separate resolution. [LAN games](lan-game.md) · [Project merges](merge.md)

## Validation and remaining work

The Windows development runs covered Vulkan rendering, progress recovery, project merges and two story endings. The recording check compared 480 frames across four short clips. Android checks used x86-64 emulators with 4 KiB and 16 KiB pages. LAN checks used processes on one Windows host.

| Priority | Next checks |
| --- | --- |
| P0 | Exercise upgrades in a real Windows profile, build with the installed tools and check recovery during concurrent asset edits. |
| P1 | Compare large rigs, moving shadows, wet surfaces and contact sounds across GPUs. Measure frame time and power. |
| P2 | Reproduce the complete chapter manually and through NodeSCP, transfer it to another project and compare playback, rewards and recorded audio. |
| P3 | Test physical ARM64 hardware, prolonged Android WebView use, two LAN hosts, multi-asset merges and world traversal. |

In 70 paired Vulkan runs across five streaming cases, the median transition frame for eight duplicate rocks fell from 78.75 to 31.33 ms. Two models with separate images took 52.57 ms, up from 50.13 ms. All measured transitions after warm-up exceeded the 16.67 ms budget at 60 FPS. Follow the [streaming investigation](https://github.com/dangSonw/Node_Engine/issues/12), [build measurements](https://github.com/dangSonw/Node_Engine/issues/1) and [creator checklist](https://github.com/dangSonw/Node_Engine/issues/32).

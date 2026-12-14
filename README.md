<img src="https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@dc9a8497f6746cdef114453949559c6c15249941/docs/images/release-1.0.0/nodeengine.png" width="84" alt="NodeEngine logo">

# NodeEngine 2.0.0

NodeEngine is a Windows editor for 2D and 3D games and interactive apps. Connect typed nodes, edit a scene while it runs, or use NodeSCP to try a change against a replay before adding it to the graph.

[What's new in 2.0.0](docs/release-2.0.0.md) · [Build from source](docs/getting-started.md#run-200-from-source) · [Documentation](docs/README.md) · [Open issues](https://github.com/dangSonw/Node_Engine/issues/45)

## Willowmere

| Sunrise over the lake · Natural Ultra | Wildflowers along the shore · Day |
| --- | --- |
| [![Low sunlight reflecting on Willowmere beneath the mountains](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@dc9a8497f6746cdef114453949559c6c15249941/docs/images/games/willowmere.png)](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@dc9a8497f6746cdef114453949559c6c15249941/docs/images/games/willowmere.png) | [![Lupines, daisies and birches beside the water](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@dc9a8497f6746cdef114453949559c6c15249941/docs/images/games/willowmere-shore.png)](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@dc9a8497f6746cdef114453949559c6c15249941/docs/images/games/willowmere-shore.png) |
| **Mist across the valley · Mystic** | **Starlight on the water · Night** |
| [![Turquoise mist softening the ridges beyond the lake](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@dc9a8497f6746cdef114453949559c6c15249941/docs/images/games/willowmere-mist.png)](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@dc9a8497f6746cdef114453949559c6c15249941/docs/images/games/willowmere-mist.png) | [![Pine silhouettes and stars reflected in the dark lake](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@dc9a8497f6746cdef114453949559c6c15249941/docs/images/games/willowmere-night.png)](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@dc9a8497f6746cdef114453949559c6c15249941/docs/images/games/willowmere-night.png) |

All four frames come from the Windows game. Walk the shore with **WASD** and press **Tab** to compare lighting, shadows, water reflections and rendering quality. The editable project uses glTF models and visual nodes. [Download the 1.7.0 Windows demo](https://github.com/dangSonw/Node_Engine/releases/download/v1.7.0/Willowmere-Windows-x64.zip) · [Open the project](examples/Willowmere/Willowmere.nen) · [Controls and scene guide](examples/Willowmere/README.md)

## 2D and 3D game previews

| Gió Lụa · 2D | Vịnh San Hô · 3D |
| --- | --- |
| [![A glider approaches a gold star above a mountain lake at sunset](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@8618b75c4f8d5fc456810b3fe516e67f3c528bb0/docs/images/release-2.0.0/flight-2d.png)](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@8618b75c4f8d5fc456810b3fe516e67f3c528bb0/docs/images/release-2.0.0/flight-2d.png) | [![An aircraft follows a river through a gold ring between wooded cliffs](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@8618b75c4f8d5fc456810b3fe516e67f3c528bb0/docs/images/release-2.0.0/flight-3d.png)](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@8618b75c4f8d5fc456810b3fe516e67f3c528bb0/docs/images/release-2.0.0/flight-3d.png) |

Both Windows captures show a health display, score, timer, progress bar and touch controls. [Build the HUD](docs/ui.md#show-health-progress-and-an-icon) · [Arrange sprite layers](docs/sprites.md) · [Control materials and reflections](docs/materials.md)

## Headland · 3D scene

[![Headland at sunset, with the beacon lit above the pier and seabirds over the water](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@8618b75c4f8d5fc456810b3fe516e67f3c528bb0/docs/images/release-2.0.0/headland.png)](docs/nodescp-scene.md#rebuild-headland)

[Rebuild Headland](docs/nodescp-scene.md#rebuild-headland) from the included [47-command recipe](examples/headland.nodescp). Change the lamp emission, position the camera or adjust the water. Preview the batch before applying it, then edit the resulting scene in the Inspector.

## Try it

1. Follow the [Windows source setup](docs/getting-started.md#run-200-from-source) for version 2.0.0. If you use an older editor too, work on a copy. Saving a `.nen` project raises its minimum engine version to 2.0.0.
2. Open [Willowmere](examples/Willowmere/Willowmere.nen) or create a blank project. In 2D, inspect the depth of each sprite layer. In 3D, orbit the scene. Press **F5** to play, **F6** to pause and **Shift+F5** to stop.
3. Select a node and press **F1** for its ports and examples. Change **Mode** in the Inspector, or use **Graph → Clean Up Graph…** to review redundant nodes and inline constants in one undoable edit.

## Features

- **Graphs and code.** Choose from 222 grouped entries on a blank main graph. Import supported [JavaScript or Python formulas](docs/functions.md), write [custom C++ nodes](docs/node-code-editor.md) and [replay an edit](docs/nodescp.md#build-a-scene-and-test-it-in-one-request).
- **Art and animation.** Import [models, sprites and audio](docs/nodescp-assets.md). Edit [geometry](docs/mesh-editing.md), [animation clips](docs/animation.md), [timeline cues](docs/camera.md#cutscene-timeline) and [positional sound](docs/audio.md).
- **Games and apps.** Preview native games with SDL3 GPU and Vulkan, export a Windows C++ game or build a native Android debug APK. [Live App Designer](docs/live-app.md) supports browser and Android WebView apps, including signed app APKs.

Original code and documentation use the [MIT license](LICENSE). Bundled components retain their [third-party licenses](THIRD_PARTY.md).

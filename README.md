<img src="https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@dc9a8497f6746cdef114453949559c6c15249941/docs/images/release-1.0.0/nodeengine.png" width="84" alt="NodeEngine logo">

# NodeEngine 1.7.0

NodeEngine is a Windows editor for building 2D and 3D games with visual graphs and portable apps with interactive layouts. Preview a project as you edit, export a standalone C++ game, or package an app for the browser or Android.

[Windows releases](https://github.com/dangSonw/Node_Engine/releases) · [Getting started](docs/getting-started.md) · [Documentation](docs/README.md) · [What's new in 1.7.0](docs/release-1.7.0.md)

## Willowmere

| Sunrise over the lake · Natural Ultra | Wildflowers along the shore · Day |
| --- | --- |
| [![Low sunlight reflecting on Willowmere beneath the mountains](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@dc9a8497f6746cdef114453949559c6c15249941/docs/images/games/willowmere.png)](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@dc9a8497f6746cdef114453949559c6c15249941/docs/images/games/willowmere.png) | [![Lupines, daisies and birches beside the water](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@dc9a8497f6746cdef114453949559c6c15249941/docs/images/games/willowmere-shore.png)](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@dc9a8497f6746cdef114453949559c6c15249941/docs/images/games/willowmere-shore.png) |
| **Mist across the valley · Mystic** | **Starlight on the water · Night** |
| [![Turquoise mist softening the ridges beyond the lake](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@dc9a8497f6746cdef114453949559c6c15249941/docs/images/games/willowmere-mist.png)](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@dc9a8497f6746cdef114453949559c6c15249941/docs/images/games/willowmere-mist.png) | [![Pine silhouettes and stars reflected in the dark lake](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@dc9a8497f6746cdef114453949559c6c15249941/docs/images/games/willowmere-night.png)](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@dc9a8497f6746cdef114453949559c6c15249941/docs/images/games/willowmere-night.png) |

All four frames come from the Windows game. Walk the shore with **WASD** and press **Tab** to compare lighting, shadows, water reflections and rendering quality. The editable project uses glTF models and visual nodes. [Download the Windows demo](https://github.com/dangSonw/Node_Engine/releases/download/v1.7.0/Willowmere-Windows-x64.zip) · [Open the project](examples/Willowmere/Willowmere.nen) · [Controls and scene guide](examples/Willowmere/README.md)

## Features

- **Visual programming.** Connect typed nodes for events, input, functions, timers and saved data. Add custom C++ nodes or start from the editable Flappy Bird and Isometric Snake projects.
- **Scene and game tools.** Edit entities, prefabs, terrain, cameras, physics and animation. Preview with SDL3 GPU and Vulkan, inspect a paused scene and apply compatible graph or HUD edits while the game runs.
- **Live App Designer.** Select a control in the running app, change its layout, text or style, undo edits and pin visual notes for an AI collaborator.
- **Android and web export.** Export offline HTML, build or sign a portable app APK, and run it on an Android emulator or connected device. Native Android games have a separate debug APK workflow.
- **Settings and plugins.** Configure the editor and enable NodeSCP for local AI tools to read projects, make validated changes and drive previews.

With CubeTest open on Windows, the editor and native preview used about **280 MiB of RAM combined**.

Original code and documentation use the [MIT license](LICENSE). Bundled components retain their [third-party licenses](THIRD_PARTY.md).
